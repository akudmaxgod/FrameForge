"""Everything the niche search takes from YouTube: results, original titles, channel statistics."""
from __future__ import annotations

import base64
import http.client
import json
import random
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from html import unescape

from .breakout import long_uploads
from .languages import CYR, LANGUAGES, RUSSIAN, detect
from .verdict import FROM_SEARCH, upload_hits

# Фильтры поиска YouTube (параметр sp). Дата: 3 = неделя, 4 = месяц, 5 = год.
# Длительность: D = 4-20 мин, C = > 20 мин.
SP = {
    ("week", "medium"): "EgQIAxgD", ("week", "long"): "EgQIAxgC",
    ("month", "medium"): "EgQIBBgD", ("month", "long"): "EgQIBBgC",
    ("year", "medium"): "EgQIBRgD", ("year", "long"): "EgQIBRgC",
}
# То же с сортировкой по популярности: приводит хиты, которых нет в обычной выдаче.
SP_POPULAR = {key: urllib.parse.quote(base64.b64encode(b"\x08\x03" + base64.b64decode(value)).decode())
              for key, value in SP.items()}
SP_DATE_ONLY = {"week": "EgIIAw%3D%3D", "month": "EgIIBA%3D%3D", "year": "EgIIBQ%3D%3D"}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
POPULAR = 20        # роликов из выдачи «по популярности»: дальше идут уже слабые
WEB_LIMIT = 15      # каналов за раз без ключа API: страницы открываются медленно
YDL_OPTS = {"extract_flat": "in_playlist", "quiet": True, "no_warnings": True,
            "ignoreerrors": True, "socket_timeout": 20}


def pause(lo=0.8, hi=2.0):
    time.sleep(random.uniform(lo, hi))


def days_since(iso: str | None) -> int | None:
    if not iso:
        return None
    d = date.fromisoformat(iso[:10])
    return (date.today() - d).days


def thumb(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


@dataclass
class Video:
    id: str
    title: str
    views: int
    duration: int
    channel_id: str
    channel: str
    keyword: str
    source: str = "поиск"          # поиск / расширение

    @property
    def url(self):
        return f"https://www.youtube.com/watch?v={self.id}"


@dataclass
class Channel:
    id: str
    name: str = ""
    handle: str = ""
    subs: int | None = None
    total_views: int | None = None
    video_count: int | None = None
    joined: str | None = None          # дата создания канала (ISO)
    first_upload: str | None = None    # дата первого видео (только с API)
    uploads: list[dict] = field(default_factory=list)  # последние видео канала
    data_source: str = ""              # api / web
    fetched: str = ""
    error: str = ""
    language: str = ""                 # язык поиска, которым найден канал; пусто -- неизвестен

    @property
    def url(self):
        return f"https://www.youtube.com/channel/{self.id}"

    @property
    def age_days(self):
        """Реальный возраст: от первого видео, если известно, иначе от создания канала."""
        return days_since(self.first_upload) if self.first_upload else days_since(self.joined)

    @property
    def views_per_video(self):
        if self.total_views and self.video_count:
            return self.total_views // self.video_count
        return None

    @property
    def recent_views(self):
        return [u.get("views") or 0 for u in long_uploads(self)]

    @property
    def median_recent(self):
        v = self.recent_views
        return int(statistics.median(v)) if v else None

    @property
    def long_share(self):
        d = [u["duration"] for u in self.uploads if u.get("duration")]
        return round(sum(x >= 600 for x in d) / len(d), 2) if d else None


def parse_count(text: str | None) -> int | None:
    """'11K subscribers' -> 11000, '16,331,266 views' -> 16331266, 'No views' -> 0."""
    if not text:
        return None
    t = text.strip().lower()
    if t.startswith("no "):
        return 0
    m = re.match(r"([\d.,]+)\s*([kmb])?", t)
    if not m:
        return None
    num, suf = m.group(1), m.group(2)
    if suf:
        return int(float(num.replace(",", "")) * {"k": 1e3, "m": 1e6, "b": 1e9}[suf])
    return int(num.replace(",", "").replace(".", ""))


def parse_joined(text: str | None) -> str | None:
    if not text:
        return None
    m = re.search(r"Joined\s+(\w{3})\w*\s+(\d{1,2}),\s+(\d{4})", text)
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%b %d %Y").date().isoformat()
    except ValueError:
        return None


def parse_iso_duration(s: str | None) -> int:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def _json_str(html: str, key: str) -> str | None:
    for pat in (r'"%s":"([^"]*)"', r'"%s":\{"content":"([^"]*)"', r'"%s":\{"simpleText":"([^"]*)"'):
        m = re.search(pat % key, html)
        if m:
            return m.group(1)
    return None


class SearchUnavailable(Exception):
    """YouTube не ответил на поиск. Это не то же самое, что «ничего не нашлось»."""


class _Errors:
    """yt-dlp не бросает ошибку, а пишет её в журнал и отдаёт пустой список."""

    def __init__(self):
        self.count = 0

    def debug(self, message):
        pass

    info = warning = debug

    def error(self, message):
        self.count += 1


def _search_url(url: str, n: int, keyword: str, source: str) -> list[Video]:
    import yt_dlp
    errors = _Errors()
    with yt_dlp.YoutubeDL({**YDL_OPTS, "playlistend": n, "logger": errors}) as y:
        info = y.extract_info(url, download=False)
    if info is None or (errors.count and not any(info.get("entries") or [])):
        raise SearchUnavailable()
    info = {**info, "entries": list(info.get("entries") or [])}
    out = []
    for e in info.get("entries") or []:
        if e and e.get("channel_id") and e.get("id"):
            out.append(Video(e["id"], e.get("title") or "", e.get("view_count") or 0, e.get("duration") or 0,
                             e["channel_id"], e.get("channel") or "", keyword, source))
    return out


def search(keyword: str, period: str, per_query: int, popular: bool = True) -> list[Video]:
    out: list[Video] = []
    failed = 0
    orders = ((SP, per_query, FROM_SEARCH), (SP_POPULAR, min(per_query, POPULAR), "популярное"))
    for filters, count, source in orders if popular else orders[:1]:
        for dur in ("medium", "long"):
            url = ("https://www.youtube.com/results?search_query="
                   + urllib.parse.quote_plus(keyword) + "&sp=" + filters[(period, dur)])
            try:
                out += _search_url(url, count, keyword, source)
            except SearchUnavailable:
                failed += 1
            pause()
    if failed and not out:
        raise SearchUnavailable()
    return out


def original_title(video_id: str) -> str | None:
    """Название, как его написал автор."""
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(
        f"https://www.youtube.com/watch?v={video_id}", safe="")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=8) as reply:
            return json.loads(reply.read(200_000).decode("utf-8"))["title"]
    except Exception:  # закрытое встраивание или сеть: останется прежнее название
        return None


def restore_titles(titles: dict[str, str], language=None) -> dict[str, str]:
    """{id: настоящее название} для роликов, чьё название YouTube перевёл на английский.

    Без языка (канал добавлен по ссылке) настоящими считаются названия на любом языке."""
    if language and language.russian:
        doubtful = [i for i, title in titles.items() if not CYR.search(title)]
    else:   # и английский поиск тоже: за английским названием бывает ролик на испанском
        doubtful = [i for i, title in titles.items() if detect(title) in (None, "en")]
    with ThreadPoolExecutor(max_workers=6) as ex:
        found = zip(doubtful, ex.map(original_title, doubtful))
        return {i: title for i, title in found
                if title and (CYR.search(title) or not (language and language.russian))}


def related(v: Video, ref_title: str, keyword: str, language=RUSSIAN) -> bool:
    """Видео из расширенного поиска по теме: содержит слово запроса или >= 2 слов хита."""
    return language.shares(keyword, v.title) or len(language.stems(v.title) & language.stems(ref_title)) >= 2


def search_title(title: str, keyword: str, period: str, n: int = 20, language=RUSSIAN) -> list[Video]:
    url = ("https://www.youtube.com/results?search_query="
           + urllib.parse.quote_plus(title[:90]) + "&sp=" + SP_DATE_ONLY[period])
    try:
        res = [v for v in _search_url(url, n, keyword, "расширение") if related(v, title, keyword, language)]
    except SearchUnavailable:
        res = []
    pause()
    return res


def web_about(ch: Channel):
    req = urllib.request.Request(
        f"https://www.youtube.com/channel/{ch.id}/about?hl=en&gl=US",
        headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1"})
    html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
    ch.subs = parse_count(_json_str(html, "subscriberCountText"))
    ch.total_views = parse_count(_json_str(html, "viewCountText"))
    ch.video_count = parse_count(_json_str(html, "videoCountText"))
    ch.joined = parse_joined(_json_str(html, "joinedDateText"))
    title = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    if not ch.name and title:
        ch.name = unescape(title.group(1))
    m = re.search(r'"canonicalChannelUrl":"http://www\.youtube\.com/(@[^"]+)"', html)
    if m:
        ch.handle = m.group(1)


def web_uploads(ch: Channel, n=50):
    import yt_dlp
    # Дата со страницы примерная («3 дня назад»): хранится отдельно и годится только для недельной сводки.
    rough = {"extractor_args": {"youtubetab": {"approximate_date": [""]}}}
    with yt_dlp.YoutubeDL({**YDL_OPTS, **rough, "playlistend": n}) as y:
        info = y.extract_info(f"https://www.youtube.com/channel/{ch.id}/videos", download=False) or {}
    ch.uploads = [{"id": e["id"], "title": e.get("title") or "", "views": e.get("view_count") or 0,
                   "duration": e.get("duration") or 0, "published": None,
                   "about": date.fromtimestamp(e["timestamp"]).isoformat() if e.get("timestamp") else None}
                  for e in (info.get("entries") or []) if e and e.get("id")]
    names = restore_titles({u["id"]: u["title"] for u in upload_hits(ch)}, LANGUAGES.get(ch.language))
    for upload in ch.uploads:
        upload["title"] = names.get(upload["id"], upload["title"])


def web_enrich(ch: Channel, max_age: int | None = None) -> Channel:
    """max_age: ролики канала старше стольких дней не нужны, хватит первой страницы."""
    for attempt in range(3):
        try:
            web_about(ch)
            if max_age is None or ch.age_days is None or ch.age_days <= max_age:
                pause(0.5, 1.5)
                web_uploads(ch)
            ch.error = ""
            break
        except Exception as e:
            ch.error = f"{type(e).__name__}: {e}"[:200]
            time.sleep(5 * (attempt + 1))
    ch.data_source = "web"
    ch.fetched = date.today().isoformat()
    pause()
    return ch


class QuotaExceeded(Exception):
    pass


class YouTubeAPI:
    BASE = "https://www.googleapis.com/youtube/v3/"

    def __init__(self, key: str):
        self.key = key
        self.units = 0
        self._lock = threading.Lock()

    def get(self, endpoint: str, **params) -> dict:
        params["key"] = self.key
        url = self.BASE + endpoint + "?" + urllib.parse.urlencode(params)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=25) as r:
                    with self._lock:
                        self.units += 1
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "ignore")
                if "quotaExceeded" in body or "dailyLimitExceeded" in body:
                    raise QuotaExceeded("квота API на сегодня исчерпана")
                if "API key not valid" in body or "API_KEY_INVALID" in body:
                    raise RuntimeError("неверный ключ API")
                if "accessNotConfigured" in body or "SERVICE_DISABLED" in body:
                    raise RuntimeError("в проекте Google не включён YouTube Data API v3")
                if e.code in (400, 403, 404):
                    reason = re.search(r'"reason":\s*"([^"]+)"', body)
                    raise RuntimeError(f"API отказал ({e.code}): {reason.group(1) if reason else "запрос отклонён"}")
                time.sleep(3 * (attempt + 1))
            except (OSError, http.client.HTTPException, ValueError):    # also a connection lost in the middle of the reply
                time.sleep(3 * (attempt + 1))
        raise RuntimeError(f"API недоступен: {endpoint}")

    def check(self):
        self.get("videos", part="id", id="dQw4w9WgXcQ")

    def channels(self, ids: list[str]) -> dict[str, dict]:
        out = {}
        for i in range(0, len(ids), 50):
            d = self.get("channels", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]),
                         maxResults=50)
            for it in d.get("items", []):
                out[it["id"]] = it
        return out

    def playlist(self, pid: str, max_pages: int) -> tuple[list[tuple[str, str]], bool]:
        """[(video_id, published)], дошли ли до самого первого видео."""
        items, token, pages = [], None, 0
        while pages < max_pages:
            p = {"part": "contentDetails", "playlistId": pid, "maxResults": 50}
            if token:
                p["pageToken"] = token
            try:
                d = self.get("playlistItems", **p)
            except RuntimeError as e:
                if "playlistNotFound" in str(e):
                    return items, True
                raise
            pages += 1
            for it in d.get("items", []):
                cd = it.get("contentDetails", {})
                items.append((cd.get("videoId"), cd.get("videoPublishedAt")))
            token = d.get("nextPageToken")
            if not token:
                return items, True
        return items, False

    def videos(self, ids: list[str]) -> dict[str, dict]:
        out = {}
        for i in range(0, len(ids), 50):
            d = self.get("videos", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]),
                         maxResults=50)
            for it in d.get("items", []):
                out[it["id"]] = it
        return out


def api_enrich_all(api: YouTubeAPI, chans: list[Channel], workers: int, history_pages: int):
    info = api.channels([c.id for c in chans])
    for c in chans:
        it = info.get(c.id)
        if not it:
            c.error = "канал не найден в API"
            continue
        sn, st = it.get("snippet", {}), it.get("statistics", {})
        c.name = sn.get("title") or c.name
        c.handle = sn.get("customUrl") or c.handle
        c.joined = (sn.get("publishedAt") or "")[:10] or None
        c.subs = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0))
        c.total_views = int(st.get("viewCount", 0))
        c.video_count = int(st.get("videoCount", 0))
        c.data_source = "api"
        c.fetched = date.today().isoformat()

    def one(c: Channel):
        if c.error:
            return
        pid = info[c.id].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
        if not pid:
            return
        items, complete = api.playlist(pid, history_pages)
        dated = [d for _, d in items if d]
        if complete and dated:
            c.first_upload = min(dated)[:10]
        recent = [v for v, _ in items[:50] if v]
        if len(items) > 50 and pid.startswith("UU"):
            # Shorts вытесняют длинные ролики из последних 50; у YouTube есть отдельный список только длинных.
            try:
                recent = [v for v, _ in api.playlist("UULF" + pid[2:], 1)[0] if v] or recent
            except RuntimeError:
                pass
        c._recent_ids = recent  # type: ignore[attr-defined]

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        list(ex.map(one, chans))

    all_ids = [v for c in chans for v in getattr(c, "_recent_ids", [])]
    vinfo = api.videos(all_ids)
    for c in chans:
        ups = []
        for vid in getattr(c, "_recent_ids", []):
            it = vinfo.get(vid)
            if not it:
                continue
            sn, st = it.get("snippet", {}), it.get("statistics", {})
            ups.append({"id": vid, "title": sn.get("title", ""), "language": sn.get("defaultAudioLanguage"), "views": int(st.get("viewCount", 0)),
                        "likes": int(st.get("likeCount", 0)) if "likeCount" in st else None,
                        "comments": int(st.get("commentCount", 0)) if "commentCount" in st else None,
                        "duration": parse_iso_duration(it.get("contentDetails", {}).get("duration")),
                        "published": sn.get("publishedAt")})
        c.uploads = ups
        if hasattr(c, "_recent_ids"):
            del c._recent_ids


def load_channels(ids: list[str], key: str, workers: int = 3) -> tuple[list[Channel], list[str]]:
    """(каналы со свежей статистикой, id недоступных). Без ключа -- со страниц и не больше WEB_LIMIT за раз."""
    chans = [Channel(id=i) for i in ids]
    if key:
        api = YouTubeAPI(key)
        try:
            for start in range(0, len(chans), 50):
                api_enrich_all(api, chans[start:start + 50], workers, 4)
        except (RuntimeError, QuotaExceeded):
            pass
    left = [c for c in chans if c.data_source != "api" and not c.error][:WEB_LIMIT]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(web_enrich, left))
    # Удалённый канал открывается страницей без имени: сохранять о нём нечего.
    good = [c for c in chans if c.data_source and c.name and not c.error]
    return good, [c.id for c in chans if c not in good and (c.error or c.data_source)]
