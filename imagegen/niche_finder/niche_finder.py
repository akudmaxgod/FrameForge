"""YouTube niche analysis, adapted from the standalone niche-finder project."""
from __future__ import annotations

import json
import random
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict, fields, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MSK = timezone(timedelta(hours=3))
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

# Фильтры поиска YouTube (параметр sp). Дата: 3 = неделя, 4 = месяц, 5 = год.
# Длительность: D = 4-20 мин, C = > 20 мин.
SP = {
    ("week", "medium"): "EgQIAxgD", ("week", "long"): "EgQIAxgC",
    ("month", "medium"): "EgQIBBgD", ("month", "long"): "EgQIBBgC",
    ("year", "medium"): "EgQIBRgD", ("year", "long"): "EgQIBRgC",
}
SP_DATE_ONLY = {"week": "EgIIAw%3D%3D", "month": "EgIIBA%3D%3D", "year": "EgIIBQ%3D%3D"}

SEED_KEYWORDS = [
    "история СССР", "тайны истории", "документальный фильм", "необъяснимые явления",
    "криминальные истории", "психология отношений", "биография", "истории из жизни",
    "загадки древних цивилизаций", "космос документальный", "катастрофы расследование",
    "реальные истории преступлений", "как устроено", "экономика простым языком",
    "военная история", "жизнь в деревне", "заброшенные места", "мистические истории",
    "истории успеха", "разбор фильма", "аудиокнига рассказ", "древний мир",
]

STOPWORDS = set("""
это как что для так все его она они был была были быть или если чем при про над
под без уже еще ещё тот эта эти этот того тоже только когда где кто там тут вот
очень даже всех всего себя свой своя свои свою может можно нужно надо будет почему
зачем какой какая какие какое который которая которые него неё нее них ним ними
после перед через между также почти всегда никогда сегодня теперь просто самый самая
the and for with you your this that from what how why are was were
""".split())

CYR = re.compile(r"[а-яё]", re.I)
UKR_ONLY = re.compile(r"[іїєґ]", re.I)
WORD = re.compile(r"[a-zа-яё0-9]+", re.I)

_print_lock = threading.Lock()


def log(*a):
    with _print_lock:
        print(*a, flush=True)


def pause(lo=0.8, hi=2.0):
    time.sleep(random.uniform(lo, hi))


def fmt(n):
    if n is None:
        return "?"
    for d, s in ((1e6, "M"), (1e3, "K")):
        if n >= d:
            return f"{n / d:.1f}".rstrip("0").rstrip(".") + s
    return str(n)


def days_since(iso: str | None) -> int | None:
    if not iso:
        return None
    d = date.fromisoformat(iso[:10])
    return (date.today() - d).days


def thumb(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


from .microniches import find_groups, find_sellers, pick_hits
from .verdict import FROM_HITS, Topic, assess, is_newcomer, upload_hits

# ----------------------------------------------------------------------------- data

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
        return [u.get("views") or 0 for u in self.uploads]

    @property
    def median_recent(self):
        v = self.recent_views
        return int(statistics.median(v)) if v else None

    @property
    def long_share(self):
        d = [u["duration"] for u in self.uploads if u.get("duration")]
        return round(sum(x >= 600 for x in d) / len(d), 2) if d else None


# ----------------------------------------------------------------------------- parsing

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


# ----------------------------------------------------------------------------- search (yt-dlp)

YDL_OPTS = {"extract_flat": "in_playlist", "quiet": True, "no_warnings": True,
            "ignoreerrors": True, "socket_timeout": 20}


def _search_url(url: str, n: int, keyword: str, source: str) -> list[Video]:
    import yt_dlp
    with yt_dlp.YoutubeDL({**YDL_OPTS, "playlistend": n}) as y:
        info = y.extract_info(url, download=False) or {}
    out = []
    for e in info.get("entries") or []:
        if e and e.get("channel_id") and e.get("id"):
            out.append(Video(e["id"], e.get("title") or "", e.get("view_count") or 0, e.get("duration") or 0,
                             e["channel_id"], e.get("channel") or "", keyword, source))
    return out


def search(keyword: str, period: str, per_query: int) -> list[Video]:
    out: list[Video] = []
    for dur in ("medium", "long"):
        url = ("https://www.youtube.com/results?search_query="
               + urllib.parse.quote_plus(keyword) + "&sp=" + SP[(period, dur)])
        out += _search_url(url, per_query, keyword, "поиск")
        pause()
    return out


def stems(text: str) -> set[str]:
    """Основы значимых слов (первые 5 букв) -- грубо, но не зависит от падежей."""
    return {w.lower()[:5] for w in WORD.findall(text) if len(w) >= 4 and w.lower() not in STOPWORDS
            and not w.isdigit()}


def related(v: Video, ref_title: str, keyword: str) -> bool:
    """Видео из расширенного поиска по теме: содержит слово запроса или >= 2 слов хита."""
    st = stems(v.title)
    return bool(st & stems(keyword)) or len(st & stems(ref_title)) >= 2


def search_title(title: str, keyword: str, period: str, n: int = 20) -> list[Video]:
    url = ("https://www.youtube.com/results?search_query="
           + urllib.parse.quote_plus(title[:90]) + "&sp=" + SP_DATE_ONLY[period])
    res = [v for v in _search_url(url, n, keyword, "расширение") if related(v, title, keyword)]
    pause()
    return res


# ----------------------------------------------------------------------------- query ideas

SUGGEST_TEMPLATES = ["{s}", "{s} ", "как {s}", "почему {s}", "история {s}", "как делают {s}",
                     "из чего делают {s}", "что будет если {s}", "почему нельзя {s}", "кто придумал {s}",
                     "{s} в ссср", "правда о {s}", "секреты {s}", "тайна {s}"]
SUGGEST_LETTERS = "абвгдежзиклмнопрстуфхцчшэюя"


def _suggest_one(q: str) -> list[str]:
    url = ("https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=ru&gl=RU&q="
           + urllib.parse.quote(q))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        data = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "ignore"))
        return [x for x in data[1] if isinstance(x, str)]
    except Exception:
        return []


def suggest_queries(seed: str, deep: bool = True) -> list[tuple[str, int]]:
    """Подсказки поиска YouTube по слову: [(запрос, сколько раз встретился)], лучшие сверху.

    Без квоты API. deep=True -- ещё и «слово + а..я» (как люди дописывают запрос)."""
    seed = seed.strip().lower()
    if not seed:
        return []
    queries = [t.format(s=seed) for t in SUGGEST_TEMPLATES]
    if deep:
        queries += [f"{seed} {ch}" for ch in SUGGEST_LETTERS]
    score: Counter = Counter()
    first_seen: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for qi, res in enumerate(ex.map(_suggest_one, queries)):
            for pos, sug in enumerate(res):
                sug = sug.strip().lower()
                if not CYR.search(sug) or sug == seed or UKR_ONLY.search(sug):
                    continue
                score[sug] += 10 - min(pos, 9)  # выше в подсказках -- популярнее
                first_seen.setdefault(sug, qi * 100 + pos)
    return sorted(score.items(), key=lambda kv: (-kv[1], first_seen[kv[0]]))


# ----------------------------------------------------------------------------- channels: web

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def web_about(ch: Channel):
    req = urllib.request.Request(
        f"https://www.youtube.com/channel/{ch.id}/about?hl=en&gl=US",
        headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1"})
    html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
    ch.subs = parse_count(_json_str(html, "subscriberCountText"))
    ch.total_views = parse_count(_json_str(html, "viewCountText"))
    ch.video_count = parse_count(_json_str(html, "videoCountText"))
    ch.joined = parse_joined(_json_str(html, "joinedDateText"))
    m = re.search(r'"canonicalChannelUrl":"http://www\.youtube\.com/(@[^"]+)"', html)
    if m:
        ch.handle = m.group(1)


def web_uploads(ch: Channel, n=50):
    import yt_dlp
    with yt_dlp.YoutubeDL({**YDL_OPTS, "playlistend": n}) as y:
        info = y.extract_info(f"https://www.youtube.com/channel/{ch.id}/videos", download=False) or {}
    ch.uploads = [{"id": e["id"], "title": e.get("title") or "", "views": e.get("view_count") or 0,
                   "duration": e.get("duration") or 0, "published": None}
                  for e in (info.get("entries") or []) if e and e.get("id")]


def web_enrich(ch: Channel) -> Channel:
    for attempt in range(3):
        try:
            web_about(ch)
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


# ----------------------------------------------------------------------------- channels: API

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
            except urllib.error.URLError:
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
        c._recent_ids = [v for v, _ in items[:50] if v]  # type: ignore[attr-defined]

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
            ups.append({"id": vid, "title": sn.get("title", ""), "views": int(st.get("viewCount", 0)),
                        "likes": int(st.get("likeCount", 0)) if "likeCount" in st else None,
                        "comments": int(st.get("commentCount", 0)) if "commentCount" in st else None,
                        "duration": parse_iso_duration(it.get("contentDetails", {}).get("duration")),
                        "published": sn.get("publishedAt")})
        c.uploads = ups
        if hasattr(c, "_recent_ids"):
            del c._recent_ids


@dataclass
class Rules:
    max_age_days: int = 120        # «свежий» канал: не старше
    min_subs_fresh: int = 10_000   # ...и уже набрал подписчиков
    few_videos: int = 30           # или: мало видео
    min_views_few: int = 1_000_000 # ...и много просмотров суммарно
    young_days: int = 365          # «молодой» канал: для проверки ниши и для итоговых списков
    hit_max_age: int = 180         # выстрелившее видео: не старше N дней (если дата известна)
    big_subs: int = 1_000_000      # «гигант» -- суперконкуренция
    hit_views: int = 10_000        # видео «набрало просмотры»
    outlier_x: float = 3.0         # выстрелило: в N раз больше медианы канала
    max_big_share: float = 0.25
    min_new_hits: int = 2
    min_old_hits: int = 2


def is_fresh(ch: Channel, r: Rules) -> str:
    reasons = []
    age = ch.age_days
    if age is not None and age <= r.max_age_days and (ch.subs or 0) >= r.min_subs_fresh:
        reasons.append(f"{age} дн., {fmt(ch.subs)} подп.")
    young = age is None or age <= r.max_age_days  # старый канал с парой вирусных видео -- не «свежий»
    if young and ch.video_count and ch.video_count <= r.few_videos and (ch.total_views or 0) >= r.min_views_few:
        extra = f" за {age} дн." if ch.first_upload and age is not None else ""
        reasons.append(f"{ch.video_count} видео, {fmt(ch.total_views)} просм.{extra}")
    return "; ".join(reasons)


def channel_stats(ch: Channel, r: Rules) -> dict:
    """Разбор конкурента: выстрелившие видео, частота и время выхода."""
    med = ch.median_recent or 0
    outs = []
    for u in ch.uploads:
        if u.get("duration") and u["duration"] < 180:
            continue  # Shorts не считаем: ниша про длинные видео
        if med and u["views"] >= r.outlier_x * med and u["views"] >= r.hit_views:
            outs.append({**u, "x": round(u["views"] / med, 1)})
    outs.sort(key=lambda u: -u["x"])

    res = {"outliers": outs, "per_week": None, "gap_days": None, "weekday": None, "hour": None,
           "last_days": None, "views_per_day": None}
    pub = sorted((datetime.fromisoformat(u["published"].replace("Z", "+00:00")).astimezone(MSK)
                  for u in ch.uploads if u.get("published")), reverse=True)
    if pub:
        now = datetime.now(MSK)
        res["last_days"] = (now - pub[0]).days
        last28 = [p for p in pub if (now - p).days <= 28]
        res["per_week"] = round(len(last28) / 4, 1)
        if len(pub) >= 2:
            gaps = [(a - b).total_seconds() / 86400 for a, b in zip(pub, pub[1:])]
            res["gap_days"] = round(statistics.median(gaps), 1)
        wd = Counter(WEEKDAYS[p.weekday()] for p in pub[:20]).most_common(2)
        res["weekday"] = ", ".join(d for d, _ in wd)
        res["hour"] = Counter(p.hour for p in pub[:20]).most_common(1)[0][0]
        vpd = [u["views"] / max((now - datetime.fromisoformat(u["published"].replace("Z", "+00:00"))).days, 1)
               for u in ch.uploads[:10] if u.get("published")]
        res["views_per_day"] = int(statistics.median(vpd)) if vpd else None
    return res


def title_insights(titles: list[str], top=12) -> tuple[str, str]:
    if not titles:
        return "", ""
    cnt = Counter()
    for t in titles:
        words = {w.lower() for w in WORD.findall(t) if len(w) >= 4 and not w.isdigit()}
        cnt.update(w for w in words if w not in STOPWORDS)
    words = ", ".join(f"{w} ({n})" for w, n in cnt.most_common(top) if n >= 2)
    n = len(titles)
    pct = lambda k: f"{round(100 * k / n)}%"
    nums = sum(bool(re.search(r"\d", t)) for t in titles)
    quest = sum("?" in t for t in titles)
    caps = sum(bool(re.search(r"\b[А-ЯЁA-Z]{4,}\b", t)) for t in titles)
    excl = sum("!" in t for t in titles)
    avg = round(statistics.mean(len(t) for t in titles))
    patterns = f"цифры {pct(nums)}, КАПС {pct(caps)}, «?» {pct(quest)}, «!» {pct(excl)}, ~{avg} символов"
    return words, patterns


# ----------------------------------------------------------------------------- output

def write_xlsx(path: Path, sheets: list[tuple[str, list[dict]]]):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    for i, (name, rows) in enumerate(sheets):
        ws = wb.active if i == 0 else wb.create_sheet()
        ws.title = name
        if not rows:
            ws.append(["нет данных"])
            continue
        heads = [head for head in rows[0] if not head.startswith("_")]
        ws.append(heads)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="C00000")
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for row in rows:
            ws.append([row.get(h) for h in heads])
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = 's'
        for j, h in enumerate(heads, 1):
            width = max(len(str(h)) // 2 + 4, *(len(str(r[h] if r[h] is not None else "")) for r in rows[:200]))
            ws.column_dimensions[get_column_letter(j)].width = min(max(width + 2, 8), 60)
            if str(h).startswith("Ссылка") or str(h) == "Превью":
                for rr in range(2, ws.max_row + 1):
                    cell = ws.cell(rr, j)
                    if isinstance(cell.value,str) and cell.value.startswith(('https://www.youtube.com/','https://i.ytimg.com/')):
                        cell.hyperlink = cell.value
                        cell.font = Font(color="0563C1", underline="single")
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        if name in ("Ниши", "Микрониши"):
            fills = {"БРАТЬ": "C6EFCE", "смотреть": "FFEB9C", "нет": "FFC7CE", "мало данных": "D9D9D9"}
            for rr in range(2, ws.max_row + 1):
                cell = ws.cell(rr, heads.index("Вердикт") + 1)
                v = cell.value
                if v in fills:
                    cell.fill = PatternFill("solid", fgColor=fills[v])
    wb.save(path)




SEED_KEYWORDS = [
    "история СССР", "тайны истории", "документальный фильм", "необъяснимые явления",
    "криминальные истории", "психология отношений", "биография", "истории из жизни",
    "загадки древних цивилизаций", "космос документальный", "катастрофы расследование",
    "реальные истории преступлений", "как устроено", "экономика простым языком",
    "военная история", "жизнь в деревне", "заброшенные места", "мистические истории",
    "истории успеха", "разбор фильма", "аудиокнига рассказ", "древний мир",
]


def analyze(keywords, options, key, progress, check_cancel, judge=None, scout=None):
    """Collect public search results and score channels with the original rules."""
    a = options
    rules = Rules(max_age_days=a['max_age'], min_subs_fresh=a['min_subs'],
                  young_days=a['young_days'], hit_max_age=a['hit_max_age'])
    api = YouTubeAPI(key) if key and not a['no_api'] else None
    if api:
        try:
            api.check()
            progress(1, 'API YouTube подключён. Доступны точные даты и статистика.')
        except (RuntimeError, QuotaExceeded):
            api = None
            progress(1, 'API YouTube недоступен. Используются данные страниц каналов.')
    videos = []
    seen = set()
    topic = Topic(judge, stems, check_cancel)

    def learn(keyword):
        topic.learn(keyword, ((v.id, v.title) for v in videos if v.keyword == keyword))

    def add(items):
        for video in items:
            pair = (video.keyword, video.id)
            if (video.duration >= a['min_duration'] * 60 and CYR.search(video.title)
                    and (a['allow_ukrainian'] or not UKR_ONLY.search(video.title)) and pair not in seen):
                seen.add(pair)
                videos.append(video)

    for index, keyword in enumerate(keywords):
        check_cancel()
        progress(int(index * 38 / len(keywords)), f'Ищу видео: {keyword}', search=(index, len(keywords)))
        add(search(keyword, a['period'], a['per_query']))
        progress(int((index + .5) * 38 / len(keywords)), f'Отсеиваю ролики не по теме: {keyword}')
        learn(keyword)
        best = sorted((v for v in videos if v.keyword == keyword and topic.has(keyword, v.id)),
                      key=lambda v: -v.views)[:a['expand']]
        for video in best:
            check_cancel()
            add(search_title(video.title, keyword, a['period']))
        learn(keyword)
        total = sum(v.keyword == keyword for v in videos)
        kept = sum(v.keyword == keyword and topic.has(keyword, v.id) for v in videos)
        progress(int((index + 1) * 38 / len(keywords)), f'«{keyword}»: по теме {kept} из {total} роликов',
                 search=(index + 1, len(keywords)))
    found = Counter(v.keyword for v in videos)
    videos = [v for v in videos if topic.has(v.keyword, v.id)]
    chans: dict[str, Channel] = {}

    def enrich(low, high):
        """Load statistics of the channels that appeared since the previous call."""
        names = {v.channel_id: v.channel for v in videos if v.channel_id and v.channel_id not in chans}
        remaining = [Channel(id=identifier, name=name) for identifier, name in names.items()]
        chans.update({c.id: c for c in remaining})
        new, total, completed = list(remaining), len(remaining), 0
        if not total:
            return
        share = lambda: low + int(completed * (high - low) / total)
        progress(low, f'Каналов для анализа: {total}', channels=(0, total))
        while api and remaining:
            check_cancel()
            batch = remaining[:50]
            try:
                api_enrich_all(api, batch, a['workers'], a['history_pages'])
            except (RuntimeError, QuotaExceeded):
                break
            remaining = remaining[len(batch):]
            completed += sum(not channel.error for channel in batch)
            progress(share(), f'Обработано каналов через API: {completed}', channels=(completed, total))
        fallback = [c for c in new if c in remaining or c.error]
        with ThreadPoolExecutor(max_workers=a['workers']) as executor:
            for start in range(0, len(fallback), a['workers']):
                check_cancel()
                for channel in executor.map(web_enrich, fallback[start:start + a['workers']]):
                    check_cancel()
                    chans[channel.id] = channel
                    completed += 1
                    progress(share(), 'Канал обработан' if not channel.error else 'Статистика канала недоступна',
                             channels=(completed, total))

    r = rules
    ok: dict[str, Channel] = {}
    stats: dict[str, dict] = {}
    sellers: set[str] = set()

    def refresh():
        """Statistics and the seller check for channels that are not processed yet."""
        fresh_ones = [c for c in chans.values() if not c.error and c.id not in ok]
        ok.update({c.id: c for c in fresh_ones})
        stats.update({c.id: channel_stats(c, r) for c in fresh_ones})
        sellers.update(find_sellers(scout, topic, [c for c in fresh_ones if is_newcomer(c, r)]))

    def niche_row(kw):
        kv = [v for v in videos if v.keyword == kw]
        ids = {v.channel_id for v in kv}
        members = [ok[cid] for cid in ids if cid in ok]
        # Успех засчитывается только по роликам на эту же тему.
        topic.learn(kw, ((u["id"], u["title"]) for c in members if is_newcomer(c, r) for u in upload_hits(c)))
        niche = assess(kw, kv, ok, topic, r, found[kw], sellers)
        titles = [o["title"] for c in members for o in stats[c.id]["outliers"] if not topic.rejected(kw, o["id"])]
        titles += [v.title for v in sorted(kv, key=lambda v: -v.views)[:15]]
        words, patterns = title_insights([t for t in dict.fromkeys(titles) if CYR.search(t)])
        pace = [stats[c.id]["per_week"] for c in members if stats[c.id]["per_week"] is not None]
        return {**niche, "Свежих растущих": sum(bool(is_fresh(c, r)) for c in members),
                "Медиана просмотров": int(statistics.median(v.views for v in kv)) if kv else 0,
                "Макс. просмотров": max((v.views for v in kv), default=0),
                "Видео/нед. у конкурентов": round(statistics.median(pace), 1) if pace else None,
                "Частые слова (выстрелившие)": words, "Шаблоны заголовков": patterns}

    enrich(40, 70)
    check_cancel()
    progress(71, 'Оценка конкуренции')
    refresh()
    niches = [niche_row(kw) for kw in keywords]

    # Что на самом деле растёт у этих новичков: темы рядом с запросом, каждая проверяется своим поиском.
    asked: dict[str, set] = {}
    for v in videos:
        asked.setdefault(v.channel_id, set()).add(v.keyword)

    def russian(u):
        return bool(CYR.search(u["title"])) and (a['allow_ukrainian'] or not UKR_ONLY.search(u["title"])) and (
            not u.get("published") or days_since(u["published"]) <= r.hit_max_age)

    micro = []
    if scout:
        progress(73, 'Ищу микрониши, где растут новички')
        hits = pick_hits([c for c in ok.values() if is_newcomer(c, r) and c.id not in sellers],
                         lambda cid: asked.get(cid, ()), a['min_duration'] * 60, russian)
        groups = find_groups(scout, topic, keywords, hits, stems)
        for index, group in enumerate(groups):
            check_cancel()
            name, low = group['name'], 74 + int(index * 20 / len(groups))
            progress(low, f'Проверяю микронишу: {name}')
            before = len(videos)
            add(replace(v, keyword=name) for v in search(group['query'], a['period'], a['per_query']))
            add(Video(u["id"], u["title"], u["views"], u.get("duration") or a['min_duration'] * 60,
                      c.id, c.name, name, FROM_HITS) for c, u in group['hits'])
            learn(name)
            found[name] = len(videos) - before
            videos = [v for v in videos if topic.has(v.keyword, v.id)]
            enrich(low, 74 + int((index + .8) * 20 / len(groups)))
            refresh()
            row = niche_row(name)
            if row['Вердикт'] == 'нет' or len({e['Канал'] for e in row['_Доказательства']}) < 2:
                progress(low, f'«{name}»: проверка не подтвердила рост новичков')
                videos = [v for v in videos if v.keyword != name]
                continue
            near = sorted({q for c, _ in group['hits'] for q in asked.get(c.id, ())})
            micro.append({**row, 'Микрониша': name, 'Запрос для поиска': group['query'],
                          'Чем цепляет': group['hook'], 'Идеи роликов': '\n'.join(group['ideas']),
                          'Рядом с запросами': ', '.join(near), '_Рядом': near})
            progress(low, f'«{name}»: {row["Вердикт"]}')
        micro.sort(key=lambda x: x["_score"], reverse=True)
        if not micro:
            progress(94, 'Микрониши, где растут сразу несколько новичков, не найдены')
    for n in niches:
        n['Рядом растёт'] = ', '.join(m['Микрониша'] for m in micro if n['Ниша (запрос)'] in m['_Рядом'])
    niches.sort(key=lambda x: x["_score"], reverse=True)
    if topic.cost:
        progress(96, f'Проверка темы через DeepSeek: ${topic.cost:.4f}')
    for n in niches + micro:
        n.pop("_score")

    best_video: dict[str, Video] = {}
    kw_by_ch: dict[str, set] = {}
    for v in videos:
        if v.channel_id not in best_video or v.views > best_video[v.channel_id].views:
            best_video[v.channel_id] = v
        kw_by_ch.setdefault(v.channel_id, set()).add(v.keyword)

    def chan_row(c: Channel):
        s, bv = stats[c.id], best_video.get(c.id)
        return {
            "Канал": c.name, "Свежий растущий": is_fresh(c, r) or "",
            "Подписчики": c.subs, "Возраст, дн.": c.age_days,
            "Возраст считан от": "1-го видео" if c.first_upload else "создания канала",
            "Создан": c.joined, "Первое видео": c.first_upload,
            "Видео на канале": c.video_count, "Просмотров всего": c.total_views,
            "Просм. на видео": c.views_per_video, "Медиана посл. видео": c.median_recent,
            "Выстреливших видео": len(s["outliers"]), "Доля длинных": c.long_share,
            "Видео/нед.": s["per_week"], "Интервал, дн.": s["gap_days"],
            "Дни выхода": s["weekday"], "Час выхода (МСК)": s["hour"],
            "Последнее видео, дн. назад": s["last_days"], "Просм./день (посл. видео)": s["views_per_day"],
            "Ниши": ", ".join(sorted(kw_by_ch.get(c.id, []))),
            "_Запросы": sorted(kw_by_ch.get(c.id, [])),
            "Лучшее видео в выдаче": bv.title if bv else "", "Его просмотры": bv.views if bv else None,
            "Ссылка на канал": c.url, "Ссылка на видео": bv.url if bv else "",
            "Данные": c.data_source,
        }

    ok = {cid: c for cid, c in ok.items() if cid in best_video}  # без каналов отклонённых микрониш
    fresh = sorted((c for c in ok.values() if is_fresh(c, r)),
                   key=lambda c: -((c.subs or 0) / max(c.age_days or 9999, 1) + (c.views_per_video or 0) / 100))
    fresh_rows = [chan_row(c) for c in fresh]
    # Итоговые списки -- только молодые каналы. Старые и крупные учитываются лишь в вердикте ниши
    # (пункты «нет суперконкуренции» и «старые набирают»), но в таблицы и галерею не попадают.
    def is_young(c: Channel) -> bool:
        return c.age_days is None or c.age_days <= r.young_days

    young = {cid: c for cid, c in ok.items() if is_young(c)}
    chan_rows = [chan_row(c) for c in sorted(young.values(),
                                             key=lambda c: -(best_video[c.id].views if c.id in best_video else 0))]

    outlier_rows = []
    for kw in dict.fromkeys(v.keyword for v in videos):
        for cid in {v.channel_id for v in videos if v.keyword == kw}:
            if cid not in young:
                continue
            for o in stats[cid]["outliers"]:
                if topic.rejected(kw, o["id"]):
                    continue
                if not CYR.search(o["title"]) or (not a['allow_ukrainian'] and UKR_ONLY.search(o["title"])):
                    continue  # ниша русскоязычная -- англоязычные хиты пропускаем
                pubd = o.get("published")
                age = days_since(pubd)
                if age is not None and age > r.hit_max_age:
                    continue  # нужны свежие хиты, а не вирусные ролики многолетней давности
                outlier_rows.append({
                    "Ниша": kw, "Канал": ok[cid].name, "Название": o["title"], "Просмотры": o["views"],
                    "× к медиане канала": o["x"], "Дата": pubd[:10] if pubd else None,
                    "Просм./день": int(o["views"] / max(age, 1)) if age is not None else None,
                    "Длительность, мин": round(o["duration"] / 60) if o.get("duration") else None,
                    "Лайки": o.get("likes"), "Комментарии": o.get("comments"),
                    "Подписчики канала": ok[cid].subs,
                    "Ссылка на видео": f"https://www.youtube.com/watch?v={o['id']}", "Превью": thumb(o["id"]),
                })
    outlier_rows.sort(key=lambda x: (x["Ниша"], -x["× к медиане канала"]))

    video_rows = [{"Ниша": v.keyword, "Источник": v.source, "Название": v.title, "Просмотры": v.views,
                   "Длительность, мин": round(v.duration / 60), "Канал": v.channel,
                   "Подписчики канала": ok[v.channel_id].subs if v.channel_id in ok else None,
                   "Ссылка на видео": v.url, "Превью": thumb(v.id)}
                  for v in sorted(videos, key=lambda v: -v.views) if v.channel_id in young]


    return [("Ниши", niches), ("Микрониши", micro), ("Свежие растущие", fresh_rows), ("Выстрелившие видео", outlier_rows),
            ("Все каналы", chan_rows), ("Видео", video_rows)]
