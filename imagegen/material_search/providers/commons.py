"""Wikimedia Commons provider implementation with 24-hour search cache, HTML sanitization, and safe download."""
import html
import io
import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any, List, Optional
from uuid import uuid4
from PIL import Image

from .base import MaterialSearchProvider, MaterialSearchItem
from ...domain import DomainError
from ...stock_secrets import sanitize_url, sanitize_error

logger = logging.getLogger(__name__)

COMMONS_API_URL = "https://commons.wikimedia.org/w/api.php"
MAX_RESOLUTION_PIXELS = 60_000_000
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
IMPORT_THUMB_SIZE = 1920
USER_AGENT = "FrameForge-Studio/2.0 (Windows; https://github.com/akudmaxgod/FrameForge; contact: dev@frameforge.local)"

ALLOWED_COMMONS_DOMAINS = (
    "commons.wikimedia.org",
    "upload.wikimedia.org",
    "wikimedia.org",
    "wikipedia.org"
)

SUPPORTED_MIME_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp"
}

def is_allowed_commons_url(url: str) -> bool:
    """Strictly validates scheme, host, port, and userinfo against Wikimedia domains."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
        if parsed.scheme.lower() != "https":
            return False
        if parsed.username or parsed.password:
            return False
        if parsed.port is not None and parsed.port != 443:
            return False
        host = (parsed.hostname or "").lower().strip()
        if not host:
            return False
        return any(host == base or host.endswith("." + base) for base in ALLOWED_COMMONS_DOMAINS)
    except Exception:
        return False

BUSY_PAUSE = 1.5
BUSY_REST = 90      # after a refusal the other queries of the job do not wait in the same queue again
BUSY_TEXT = "Поиск Wikimedia Commons сейчас перегружен, попробуйте через несколько минут."


class SafeCommonsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Enforces that redirects stay strictly within allowed HTTPS Wikimedia domains."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        full_url = urllib.parse.urljoin(req.full_url, newurl)
        if not is_allowed_commons_url(full_url):
            raise DomainError(
                f"Запрещено перенаправление на сторонний или незащищённый адрес: {sanitize_url(full_url)}",
                400
            )
        return super().redirect_request(req, fp, code, msg, headers, full_url)

def clean_html_metadata(raw_text: str) -> str:
    """Strips HTML tags and decodes entities to produce safe, clean plain text."""
    if not raw_text or not isinstance(raw_text, str):
        return ""
    # Strip HTML tags
    clean = re.sub(r"<[^>]+>", " ", raw_text)
    # Decode HTML entities (&amp;, &quot;, &#160;, etc.)
    clean = html.unescape(clean)
    # Normalize whitespace
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


class CommonsImageTooLarge(DomainError):
    pass


class WikimediaCommonsProvider(MaterialSearchProvider):
    busy_until = 0.

    def capabilities(self) -> Dict[str, Any]:
        return {
            "provider_id": "commons",
            "name": "Wikimedia Commons (Свободные медиа)",
            "media_types": ["photo"],
            "languages": ["ru", "en"],
            "auth_required": False,
            "auth_configured": True,
            "supports_user_queries": True,
            "supports_batch": True,
            "cache_policy": "24_hours",
            "limits": {
                "max_results_per_query": 50,
                "max_file_size_bytes": MAX_DOWNLOAD_BYTES,
                "max_resolution_pixels": MAX_RESOLUTION_PIXELS
            }
        }

    def canonical_query_key(self, q: str, page: int = 1, per_page: int = 20) -> str:
        clean_q = re.sub(r"\s+", " ", (q or "").strip().lower())
        return f"commons:photo:{clean_q}:p{page}:l{per_page}"

    def search(
        self,
        query: str,
        filters: Optional[Dict[str, Any]] = None,
        cursor: Optional[str] = None,
        cancellation: Optional[threading.Event] = None
    ) -> Dict[str, Any]:
        if cancellation and cancellation.is_set():
            return {"ok": False, "provider": "commons", "cancelled": True, "items": []}

        filters = filters or {}
        per_page = max(3, min(50, int(filters.get("per_page", 20))))
        page = int(cursor or 1)
        query = (query or "").strip()
        if not query:
            return {"ok": True, "provider": "commons", "items": [], "total_hits": 0, "cached": False}

        include_rendered_svg = filters.get('include_rendered_svg') is True
        query_key = self.canonical_query_key(query, page, per_page)
        if include_rendered_svg:
            query_key += ':maps-raster-v1'
        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()
        bypass_cache = bool(filters.get("bypass_cache", False))

        # 1. Check 24-hour cache
        if not bypass_cache:
            cached_row = self.db.one(
                """
                SELECT id, response_json, total_hits, expires_at
                FROM stock_search_cache
                WHERE provider = 'commons' AND query_key = ? AND expires_at > ?
                """,
                (query_key, now_iso)
            )
            if cached_row:
                try:
                    payload = json.loads(cached_row["response_json"])
                    payload["cached"] = True
                    payload["search_id"] = cached_row["id"]
                    return payload
                except Exception:
                    pass

        if time.monotonic() < self.busy_until:
            raise DomainError(BUSY_TEXT, 503)

        # 2. Build Wikimedia Commons Action API request
        # generator=search searches page titles and text in File namespace (6)
        offset = (page - 1) * per_page
        params = {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "generator": "search",
            "gsrsearch": f"file:{query}" if not query.lower().startswith("file:") else query,
            "gsrnamespace": "6",
            "gsrlimit": str(per_page),
            "gsroffset": str(offset),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1600" if include_rendered_svg else "640",
        }
        if not include_rendered_svg:
            params['iiurlheight'] = '360'

        api_url = f"{COMMONS_API_URL}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": USER_AGENT}
        )
        opener = urllib.request.build_opener(SafeCommonsRedirectHandler())

        try:
            for attempt in range(4):
                with opener.open(req, timeout=15.0) as resp:
                    raw_bytes = resp.read()
                    data = json.loads(raw_bytes.decode("utf-8"))
                # A busy search answers 200 with an error: this is not "nothing found" and must not get into the cache.
                if not data.get("error"):
                    break
                if attempt == 3 or (cancellation or threading.Event()).wait(BUSY_PAUSE * (attempt + 1)):
                    if attempt == 3:
                        self.busy_until = time.monotonic() + BUSY_REST
                    raise DomainError(BUSY_TEXT, 503)
        except DomainError:
            raise
        except urllib.error.HTTPError as err:
            if err.code == 429:
                reset_sec = int(err.headers.get("Retry-After", 60)) if hasattr(err, "headers") else 60
                raise DomainError(f"Превышен лимит запросов Wikimedia Commons. Подождите {reset_sec} с.", 429)
            safe_msg = sanitize_error(str(err.reason or err))
            raise DomainError(f"Ошибка Wikimedia Commons API: {safe_msg}", 502)
        except Exception as e:
            safe_msg = sanitize_error(str(e))
            raise DomainError(f"Ошибка подключения к Wikimedia Commons: {safe_msg}", 502)

        # 3. Parse and standardize items
        items: List[Dict[str, Any]] = []
        pages = data.get("query", {}).get("pages", [])
        total_hits = data.get("query", {}).get("searchinfo", {}).get("totalhits", len(pages))

        for page_data in pages:
            # Check page info
            page_id = str(page_data.get("pageid") or "")
            title = page_data.get("title", "")
            if not page_id or not title:
                continue

            clean_title = re.sub(r"^File:", "", title, flags=re.IGNORECASE).strip()
            imageinfo_list = page_data.get("imageinfo", [])
            if not imageinfo_list:
                continue

            info = imageinfo_list[0]
            mime = (info.get("mime") or "").lower()
            rendered_svg = include_rendered_svg and mime == 'image/svg+xml'
            if mime not in SUPPORTED_MIME_TYPES and not rendered_svg:
                continue

            width = int(info.get("width") or 0)
            height = int(info.get("height") or 0)
            file_url = info.get("url") or ""
            thumb_url = info.get("thumburl") or file_url
            if rendered_svg:
                # Commons renders the vector on its own infrastructure. Only the
                # raster derivative enters the existing image import pipeline.
                if (not is_allowed_commons_url(thumb_url)
                        or not urllib.parse.urlparse(thumb_url).path.lower().endswith('.png')):
                    continue
                file_url = thumb_url
                width = int(info.get('thumbwidth') or 0)
                height = int(info.get('thumbheight') or 0)
                if width < 1 or height < 1:
                    continue
            page_url = info.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(title)}"

            extmeta = info.get("extmetadata", {})
            artist_raw = extmeta.get("Artist", {}).get("value", "")
            credit_raw = extmeta.get("Credit", {}).get("value", "")
            desc_raw = extmeta.get("ImageDescription", {}).get("value", "")
            license_short = extmeta.get("LicenseShortName", {}).get("value", "")
            license_url = extmeta.get("LicenseUrl", {}).get("value", "")
            original_date = clean_html_metadata(extmeta.get("DateTimeOriginal", {}).get("value", ""))
            date_time = original_date or extmeta.get("DateTime", {}).get("value", "")

            author = clean_html_metadata(artist_raw) or clean_html_metadata(credit_raw) or "Wikimedia Commons contributor"
            desc = clean_html_metadata(desc_raw) or clean_title

            rights_status = "recorded_license" if license_short else "unknown"
            attribution = f"{clean_title} — Автор: {author} ({license_short})" if license_short else f"{clean_title} — {author}"

            item = MaterialSearchItem(
                provider="commons",
                external_id=page_id,
                media_type="photo",
                title=clean_title,
                description=desc,
                source_page_url=page_url,
                preview_url=thumb_url,
                thumbnail_url=thumb_url,
                large_url=file_url,
                download_url=file_url,
                author=author,
                author_url=f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(title)}",
                width=width,
                height=height,
                duration_ms=0,
                license_name=license_short or "Commons Public / Creative Commons",
                license_url=license_url or "https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia",
                attribution_text=attribution,
                rights_status=rights_status,
                retrieved_at=now_iso,
                canonical_source_id=f"commons:photo:{page_id}",
                provider_metadata={
                    "pageid": page_id,
                    "title": title,
                    "mime": mime,
                    "date": date_time,
                    "original_date": original_date,
                    "license_name": license_short,
                    "license_url": license_url,
                    "categories": extmeta.get("Categories", {}).get("value", "")
                }
            )
            item_dict = item.to_dict()
            items.append(item_dict)

            # Store / update in stock_results table
            try:
                with self.db.transaction() as conn:
                    conn.execute(
                        """
                        INSERT INTO stock_results (
                            id, provider, external_id, media_type, title, tags,
                            page_url, author, author_url, duration_sec, width, height,
                            preview_url, large_url, download_url, metadata_json, created_at
                        ) VALUES (?, 'commons', ?, 'photo', ?, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(provider, external_id) DO UPDATE SET
                            title = excluded.title,
                            tags = excluded.tags,
                            page_url = excluded.page_url,
                            author = excluded.author,
                            author_url = excluded.author_url,
                            width = excluded.width,
                            height = excluded.height,
                            preview_url = excluded.preview_url,
                            large_url = excluded.large_url,
                            download_url = excluded.download_url,
                            metadata_json = excluded.metadata_json
                        """,
                        (
                            f"commons_photo_{page_id}", page_id, clean_title, query,
                            page_url, author, item.author_url, width, height,
                            thumb_url, file_url, file_url, json.dumps(item.provider_metadata), now_iso
                        )
                    )
            except Exception as e:
                logger.warning("Failed to store stock_results for commons #%s: %s", page_id, e)

        # 4. Check cache search_id stability
        existing_cache = self.db.one(
            "SELECT id FROM stock_search_cache WHERE provider = 'commons' AND query_key = ?",
            (query_key,)
        )
        if existing_cache and existing_cache["id"]:
            search_id = existing_cache["id"]
        else:
            search_id = str(uuid4())

        expires_at = (now_utc + timedelta(hours=24)).isoformat()
        has_more = (offset + len(pages)) < total_hits
        next_cursor = str(page + 1) if has_more else None

        result_payload = {
            "ok": True,
            "provider": "commons",
            "media_type": "photo",
            "query": query,
            "page": page,
            "per_page": per_page,
            "total_hits": total_hits,
            "items": items,
            "next_cursor": next_cursor,
            "cached": False,
            "search_id": search_id,
            "rate_limit": {
                "remaining": 100,
                "limit": 100,
                "reset_at": 0
            }
        }

        # 5. Save to 24-hour cache
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO stock_search_cache (
                        id, provider, query_key, media_type, response_json, total_hits, fetched_at, expires_at
                    ) VALUES (?, 'commons', ?, 'photo', ?, ?, ?, ?)
                    ON CONFLICT(provider, query_key) DO UPDATE SET
                        id = excluded.id,
                        response_json = excluded.response_json,
                        total_hits = excluded.total_hits,
                        fetched_at = excluded.fetched_at,
                        expires_at = excluded.expires_at
                    """,
                    (
                        search_id, query_key, json.dumps(result_payload), total_hits, now_iso, expires_at
                    )
                )
        except Exception as e:
            logger.warning("Failed to save stock search cache for commons: %s", e)

        return result_payload

    def resolve(self, external_id: str, media_type: str = "photo") -> Optional[MaterialSearchItem]:
        row = self.db.one(
            "SELECT * FROM stock_results WHERE provider = 'commons' AND external_id = ?",
            (str(external_id),)
        )
        if not row:
            return None
        r = dict(row)
        meta = json.loads(r.get("metadata_json") or "{}")
        return MaterialSearchItem(
            provider="commons",
            external_id=str(r["external_id"]),
            media_type="photo",
            title=r.get("title", ""),
            description=r.get("tags", ""),
            source_page_url=r.get("page_url", ""),
            preview_url=r.get("preview_url", ""),
            thumbnail_url=r.get("preview_url", ""),
            large_url=r.get("large_url", ""),
            download_url=r.get("download_url", ""),
            author=r.get("author", ""),
            author_url=r.get("author_url", ""),
            width=int(r.get("width") or 0),
            height=int(r.get("height") or 0),
            duration_ms=0,
            license_name=meta.get('license_name') or 'Commons License',
            license_url=meta.get('license_url') or 'https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia',
            attribution_text=f"{r.get('title', '')} — {r.get('author', '')}",
            rights_status="recorded_license",
            retrieved_at=r.get("created_at", ""),
            canonical_source_id=f"commons:photo:{r['external_id']}",
            provider_metadata=meta
        )

    def _import_image(self, project_id, external_id, url, opener):
        ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
            ext = ".jpg"
        tmp_dir = self.service.media_library._project_dir(project_id) / "stock_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_file = tmp_dir / f"commons_{uuid4().hex}{ext}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

        try:
            try:
                with opener.open(req, timeout=30.0) as response, tmp_file.open("wb") as out:
                    downloaded = 0
                    while chunk := response.read(65536):
                        downloaded += len(chunk)
                        if downloaded > MAX_DOWNLOAD_BYTES:
                            raise CommonsImageTooLarge("Файл превышает допустимый лимит размера для фото (25 МБ).")
                        out.write(chunk)
            except DomainError:
                raise
            except Exception as error:
                raise DomainError(f"Ошибка скачивания файла с Wikimedia Commons: {sanitize_error(str(error))}", 502) from error

            if not downloaded:
                raise DomainError("Загруженный файл пуст или повреждён.", 502)
            try:
                with Image.open(tmp_file) as img:
                    if img.width * img.height > MAX_RESOLUTION_PIXELS:
                        raise Image.DecompressionBombError()
                    img.verify()
            except Image.DecompressionBombError as error:
                raise CommonsImageTooLarge("Изображение превышает максимальное разрешение 60 мегапикселей.") from error
            except Exception as error:
                raise DomainError("Файл повреждён или не является корректным изображением.") from error
            return self.service.media_library.import_file(
                project_id=project_id, src_path=tmp_file, original_name=f"commons_{external_id}{ext}")
        finally:
            tmp_file.unlink(missing_ok=True)

    def _scaled_url(self, external_id, original_url, opener):
        params = urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": "2",
            "pageids": external_id, "prop": "imageinfo", "iiprop": "url",
            "iiurlwidth": IMPORT_THUMB_SIZE, "iiurlheight": IMPORT_THUMB_SIZE,
        })
        req = urllib.request.Request(f"{COMMONS_API_URL}?{params}", headers={"User-Agent": USER_AGENT})
        try:
            with opener.open(req, timeout=15.0) as response:
                data = json.load(response)
            for page in data.get("query", {}).get("pages", []):
                if str(page.get("pageid")) != external_id:
                    continue
                for info in page.get("imageinfo", []):
                    url = info.get("thumburl")
                    pixels = int(info.get("thumbwidth") or 0) * int(info.get("thumbheight") or 0)
                    if url != original_url and 0 < pixels <= MAX_RESOLUTION_PIXELS and is_allowed_commons_url(url):
                        return url
        except (OSError, ValueError, TypeError, DomainError) as error:
            logger.debug("Scaled Commons image unavailable for page %s: %s", external_id, sanitize_error(str(error)))
        return None

    def _import_scaled(self, project_id, external_id, row, original_url, opener):
        large = self._scaled_url(external_id, original_url, opener)
        preview = row["preview_url"]
        if large:
            try:
                return self._import_image(project_id, external_id, large, opener)
            except DomainError:
                if preview == large or preview == original_url or not is_allowed_commons_url(preview):
                    raise
        if preview != original_url and is_allowed_commons_url(preview):
            return self._import_image(project_id, external_id, preview, opener)
        raise DomainError("Wikimedia Commons не вернула уменьшенную версию этого изображения.", 502)

    def import_selected(
        self,
        project_id: str,
        external_id: str,
        media_type: str = "photo",
        options: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        self.service.project(project_id)
        external_id = str(external_id).strip()
        if not external_id:
            raise DomainError("Не указан идентификатор материала Commons для импорта.", 400)

        stock_row = self.db.one(
            "SELECT * FROM stock_results WHERE provider = 'commons' AND external_id = ?",
            (external_id,)
        )
        if not stock_row:
            raise DomainError(f"Материал Commons #{external_id} не найден в результатах поиска.", 404)

        download_url = stock_row["download_url"] or stock_row["large_url"]
        if not download_url:
            raise DomainError("URL для загрузки материала Commons отсутствует.", 400)

        # Validate download_url safety (HTTPS scheme, exact or dot-prefixed Wikimedia domains)
        if not is_allowed_commons_url(download_url):
            parsed = urllib.parse.urlparse(download_url)
            host = (parsed.hostname or "").lower().strip()
            raise DomainError(f"Недопустимый хост: {host or download_url}. Разрешены только домены Wikimedia (HTTPS).", 400)

        opener = urllib.request.build_opener(SafeCommonsRedirectHandler())
        pixels = (stock_row["width"] or 0) * (stock_row["height"] or 0)
        if pixels <= MAX_RESOLUTION_PIXELS:
            try:
                imported_item = self._import_image(project_id, external_id, download_url, opener)
            except CommonsImageTooLarge:
                imported_item = self._import_scaled(project_id, external_id, stock_row, download_url, opener)
        else:
            imported_item = self._import_scaled(project_id, external_id, stock_row, download_url, opener)

        # Record the license associated with the original Commons file.
        metadata = json.loads(stock_row['metadata_json'] or '{}')
        license_name = metadata.get('license_name') or 'wikimedia_commons'
        source_id = str(uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO media_library_sources (
                        id, project_id, item_id, provider, external_id,
                        source_page_url, author_name, author_url, license_type, created_at
                    ) VALUES (?, ?, ?, 'commons', ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(project_id, item_id) DO UPDATE SET
                        source_page_url = excluded.source_page_url,
                        author_name = excluded.author_name,
                        author_url = excluded.author_url,
                        license_type = excluded.license_type
                    """,
                    (
                        source_id, project_id, imported_item["id"], external_id,
                        stock_row["page_url"], stock_row["author"],
                        stock_row["author_url"], license_name, now_iso
                    )
                )
        except Exception:
            pass

        return {
            "ok": True,
            "item": imported_item,
            "source": {
                "provider": "commons",
                "external_id": external_id,
                "source_page_url": stock_row["page_url"],
                "author_name": stock_row["author"],
                "author_url": stock_row["author_url"],
                "license_type": license_name
            }
        }
