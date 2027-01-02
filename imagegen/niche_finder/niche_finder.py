"""YouTube niche analysis, adapted from the standalone niche-finder project."""
from __future__ import annotations

import re
import statistics
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .breakout import KINDS, find_breakout, top_hits, trend, usual_views, views_per_day, views_per_subscriber
from .languages import LANGUAGES, RUSSIAN, detect
from .microniches import find_groups, find_sellers, label_rows, pick_hits, unlabelled
from .outlook import outlook, sides
from .verdict import FROM_HITS, MAX_COST_USD, Topic, assess, is_newcomer, upload_hits
from .youtube import (Channel, QuotaExceeded, SearchUnavailable, Video, YouTubeAPI, api_enrich_all, days_since,
                      restore_titles, search, search_title, thumb, web_enrich)

MSK = timezone(timedelta(hours=3))
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
MAX_LEADS = 12      # поисков по хитам новичков за один запуск


def fmt(n):
    if n is None:
        return "?"
    for d, s in ((1e6, "M"), (1e3, "K")):
        if n >= d:
            return f"{n / d:.1f}".rstrip("0").rstrip(".") + s
    return str(n)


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
    outs = []
    for u in ch.uploads:
        if (u.get("duration") and u["duration"] < 180) or u["views"] < r.hit_views:
            continue  # Shorts не считаем: ниша про длинные видео
        usual = usual_views(ch, u["id"])
        if usual is None or u["views"] >= r.outlier_x * usual:
            outs.append({**u, "x": round(u["views"] / usual, 1) if usual else None})
    outs.sort(key=lambda u: (-(u["x"] or 0), -u["views"]))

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


def breakout_row(ch: Channel, r: Rules, found: tuple | None) -> dict:
    kind, why = found or ("", "")
    return {"Тип": kind, "Почему взлетел": why, "Сейчас": trend(ch), "Просм./день с запуска": views_per_day(ch, r),
            "Роликов-хитов": len(upload_hits(ch)), "Просм. на подписчика": views_per_subscriber(ch),
            "_Хиты": top_hits(ch)}


def video_language(upload: dict) -> str | None:
    """Язык ролика: указанный автором (известен только с ключом YouTube), иначе по названию."""
    spoken = (upload.get("language") or "")[:3].rstrip("-")
    return detect(upload["title"]) if spoken in ("", "und", "zxx", "mul") else spoken[:2]


def is_foreign(ch: Channel, language=RUSSIAN) -> bool:
    """Название на нужном языке у такого канала -- перевод: повторить его успех на этом языке нельзя."""
    if language.russian:
        found = [detect(u["title"]) for u in upload_hits(ch)]
    else:   # короткие названия, по которым язык не понять, ни за, ни против
        found = [code for code in map(video_language, upload_hits(ch)) if code]
    return bool(found) and found.count(language.code) * 2 < len(found)


def title_insights(titles: list[str], top=12, language=RUSSIAN) -> tuple[str, str]:
    if not titles:
        return "", ""
    cnt = Counter()
    for t in titles:
        words = {w.lower() for w in language.words(t) if len(w) >= 4 and not w.isdigit()}
        cnt.update(w for w in words if w not in language.common)
    words = ", ".join(f"{w} ({n})" for w, n in cnt.most_common(top) if n >= 2)
    n = len(titles)
    pct = lambda k: f"{round(100 * k / n)}%"
    nums = sum(bool(re.search(r"\d", t)) for t in titles)
    quest = sum("?" in t for t in titles)
    caps = sum(any(w.isupper() for w in re.findall(r"\b[^\W\d_]{4,}\b", t)) for t in titles)
    excl = sum("!" in t for t in titles)
    avg = round(statistics.mean(len(t) for t in titles))
    patterns = f"цифры {pct(nums)}, КАПС {pct(caps)}, «?» {pct(quest)}, «!» {pct(excl)}, ~{avg} символов"
    return words, patterns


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


def analyze(keywords, options, key, progress, check_cancel, judge=None, scout=None):
    """Collect public search results and score channels with the original rules."""
    a = options
    lang = LANGUAGES[a.get('language', 'ru')]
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
    topic = Topic(judge, lang.about, check_cancel, keywords)
    silent = set()      # запросы, на которые YouTube не ответил

    def learn(keyword, stage='search'):
        # Самые просматриваемые -- первыми: если денег на все не хватит, ИИ проверит важное.
        own = sorted((v for v in videos if v.keyword == keyword), key=lambda v: -v.views)
        topic.learn(keyword, ((v.id, v.title) for v in own), stage)

    def learn_hits(keyword, members, stage='hits'):
        own = sorted((u for c in members for u in upload_hits(c)), key=lambda u: -u["views"])
        topic.learn(keyword, ((u["id"], u["title"]) for u in own), stage)

    def own(title):
        return lang.owns(title, a['allow_ukrainian'])

    def alien(code):
        """Чужой язык. Название без признаков языка чужое только для русского поиска."""
        return code != lang.code and (lang.russian or code is not None)

    own_channels = set()    # каналы, у которых уже встретилось название на нужном языке

    def fits(video):
        """Короткое название языка не выдаёт: тогда решают другие ролики канала и слова запроса."""
        return own(video.title) or lang.possible(video.title) and (
            video.channel_id in own_channels or lang.shares(topic.aliases.get(video.keyword, video.keyword), video.title))

    def add(items):
        items = [v for v in items if v.duration >= a['min_duration'] * 60]
        titles = restore_titles({v.id: v.title for v in items}, lang)
        for video in items:
            video.title = titles.get(video.id, video.title)
        own_channels.update(v.channel_id for v in items if own(v.title))
        for video in items:
            pair = (video.keyword, video.id)
            if fits(video) and pair not in seen:
                seen.add(pair)
                videos.append(video)

    titles_asked = set()
    for index, keyword in enumerate(keywords):
        check_cancel()
        progress(int(index * 38 / len(keywords)), f'Ищу видео: {keyword}', search=(index, len(keywords)))
        try:
            add(search(keyword, a['period'], a['per_query']))
        except SearchUnavailable:
            silent.add(keyword)
            progress(int((index + 1) * 38 / len(keywords)), f'«{keyword}»: YouTube не ответил', search=(index + 1, len(keywords)))
            if len(silent) == index + 1 >= min(3, len(keywords)):
                raise   # не отвечает совсем: ждать остальные запросы незачем
            continue
        progress(int((index + .5) * 38 / len(keywords)), f'Отсеиваю ролики не по теме: {keyword}')
        learn(keyword)
        best = sorted((v for v in videos if v.keyword == keyword and topic.has(keyword, v.id)),
                      key=lambda v: -v.views)[:a['expand']]
        for video in best:
            check_cancel()
            titles_asked.add(video.id)
            add(search_title(video.title, keyword, a['period'], language=lang))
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
        remaining = [Channel(id=identifier, name=name, language=lang.code) for identifier, name in names.items()]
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
    breakouts: dict[str, tuple] = {}
    foreign: set[str] = set()

    def refresh():
        """Statistics and the seller check for channels that are not processed yet."""
        fresh_ones = [c for c in chans.values() if not c.error and c.id not in ok and c.id not in foreign]
        foreign.update(c.id for c in fresh_ones if is_foreign(c, lang))
        fresh_ones = [c for c in fresh_ones if c.id not in foreign]
        ok.update({c.id: c for c in fresh_ones})
        stats.update({c.id: channel_stats(c, r) for c in fresh_ones})
        breakouts.update({c.id: find_breakout(c, r, is_fresh(c, r)) for c in fresh_ones})
        sellers.update(find_sellers(scout, topic, [c for c in fresh_ones if is_newcomer(c, r)]))

    def on_topic(c, words):
        """Сколько хитов канала про эти запросы; None -- ИИ их не проверял, судить нельзя."""
        pairs = [(kw, u["id"]) for u in upload_hits(c) for kw in words]
        good = {i for kw, i in pairs if topic.has(kw, i)}
        unsure = any(pair in topic.guessed or pair not in topic.known for pair in pairs)
        return len(good) if good or not unsure else None

    def niche_row(kw):
        kv = [v for v in videos if v.keyword == kw]
        ids = {v.channel_id for v in kv}
        members = [ok[cid] for cid in ids if cid in ok]
        lost = [cid for cid in ids if cid in chans and chans[cid].error]
        # Успех засчитывается только по роликам на эту же тему.
        learn_hits(kw, [c for c in members if is_newcomer(c, r)], 'hits' if kw in topic.queries else 'micro')
        niche = assess(kw, kv, ok, topic, r, found[kw], sellers)
        if kw in silent:
            niche.update({'Вердикт': 'мало данных', 'Почему': 'YouTube не ответил на этот запрос, поэтому вывода нет. '
                                                              'Повторите поиск позже.'})
        elif ids and len(lost) * 2 >= len(ids):
            niche.update({'Вердикт': 'мало данных', 'Почему': f'YouTube не отдал данные каналов: {len(lost)} из {len(ids)}, '
                                                              'поэтому вывода нет. Повторите поиск позже.'})
            niche['_score'] = (1, *niche['_score'][1:])
        elif len(lost) * 5 >= len(ids) > 0:
            niche['Риски'] = '; '.join(filter(None, (niche['Риски'], f'не загрузились каналы: {len(lost)} из {len(ids)}')))
        titles = [o["title"] for c in members for o in stats[c.id]["outliers"] if not topic.rejected(kw, o["id"])]
        titles += [v.title for v in sorted(kv, key=lambda v: -v.views)[:15]]
        words, patterns = title_insights([t for t in dict.fromkeys(titles) if not alien(detect(t))], language=lang)
        pace = [stats[c.id]["per_week"] for c in members if stats[c.id]["per_week"] is not None]
        return {**niche, "Свежих растущих": sum((breakouts.get(c.id) or [''])[0] == 'взлетел'
                                                and on_topic(c, [kw]) != 0 for c in members),
                "Медиана просмотров": int(statistics.median(v.views for v in kv)) if kv else 0,
                "Макс. просмотров": max((v.views for v in kv), default=0),
                "Видео/нед. у конкурентов": round(statistics.median(pace), 1) if pace else None,
                "Частые слова (выстрелившие)": words, "Шаблоны заголовков": patterns}

    def snowball():
        """Look for more channels by the titles of the newcomers' own hits: breakouts copy each other's topics."""
        nonlocal videos
        queues = []
        for kw in keywords:
            ids = {v.channel_id for v in videos if v.keyword == kw}
            members = [c for cid, c in ok.items() if cid in ids and is_newcomer(c, r) and cid not in sellers]
            learn_hits(kw, members)
            best = [next((u for u in upload_hits(c) if topic.has(kw, u["id"]) and u["id"] not in titles_asked), None)
                    for c in members]
            best = sorted((u for u in best if u), key=lambda u: -u["views"])[:a['expand']]
            queues.append([(kw, u) for u in best])
        # One hit of every query first, so that a long list of queries is served evenly.
        leads = [queue[n] for n in range(a['expand']) for queue in queues if n < len(queue)][:MAX_LEADS]
        if not leads:
            return
        progress(65, f'Ищу похожие каналы по хитам новичков: {len(leads)}')
        before = Counter(v.keyword for v in videos)
        for kw, upload in leads:
            check_cancel()
            add(search_title(upload["title"], kw, a['period'], language=lang))
        after = Counter(v.keyword for v in videos)
        for kw in dict.fromkeys(kw for kw, _ in leads):
            found[kw] += after[kw] - before[kw]
            learn(kw, 'hits')
        known = len(chans)
        videos = [v for v in videos if topic.has(v.keyword, v.id)]
        enrich(66, 70)
        refresh()
        progress(70, f'По хитам новичков найдено ещё каналов: {len(chans) - known}')

    enrich(40, 64)
    check_cancel()
    refresh()
    snowball()
    if foreign:
        progress(70, f'Пропущены каналы на другом языке: {len(foreign)}')
    progress(71, 'Оценка конкуренции')
    niches = [niche_row(kw) for kw in keywords]

    # Что на самом деле растёт у этих новичков: темы рядом с запросом, каждая проверяется своим поиском.
    asked: dict[str, set] = {}
    for v in videos:
        asked.setdefault(v.channel_id, set()).add(v.keyword)

    def fresh_own(u):
        return (own(u["title"]) if lang.russian else not alien(video_language(u))) and (
            not u.get("published") or days_since(u["published"]) <= r.hit_max_age)

    micro = []
    if scout:
        progress(73, 'Ищу микрониши, где растут новички')
        hits = pick_hits([c for c in ok.values() if is_newcomer(c, r) and c.id not in sellers],
                         lambda cid: asked.get(cid, ()), a['min_duration'] * 60, fresh_own)
        groups = find_groups(scout, topic, keywords, hits, lang.stems)
        for index, group in enumerate(groups):
            check_cancel()
            name, low = group['name'], 74 + int(index * 20 / len(groups))
            progress(low, f'Проверяю микронишу: {name}')
            if not lang.russian:
                topic.aliases[name] = group['query']    # имя микрониши русское, а слова роликов -- нет
            before = len(videos)
            try:
                results = search(group['query'], a['period'], a['per_query'])
            except SearchUnavailable:
                progress(low, f'«{name}»: YouTube не ответил, микрониша не проверена')
                continue
            add(replace(v, keyword=name) for v in results)
            add(Video(u["id"], u["title"], u["views"], u.get("duration") or a['min_duration'] * 60,
                      c.id, c.name, name, FROM_HITS) for c, u in group['hits'])
            learn(name, 'micro')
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
    without_ai = ('нужен ключ DeepSeek' if not scout else topic.problem if topic.failures
                  else f'кончился предел ${MAX_COST_USD} за поиск' if topic.cost >= MAX_COST_USD else '')
    if topic.problem:
        progress(95, f'ИИ отвечал не всегда: {topic.problem}. Часть роликов проверена по словам.')
    for n in niches:
        if without_ai and not micro:
            n['_Микрониши'] = without_ai    # их не искали: это не то же самое, что «не нашлось»
        n['Рядом растёт'] = ', '.join(m['Микрониша'] for m in micro if n['Ниша (запрос)'] in m['_Рядом'])
    niches.sort(key=lambda x: x["_score"], reverse=True)
    for n in niches + micro:
        n.pop("_score")

    if niches:
        progress(95, 'Оцениваю срок жизни ниш и сравниваю сильные каналы со слабыми')
        described = [(m['Микрониша'], m) for m in micro] + [(n['Ниша (запрос)'], n) for n in niches]
        described.sort(key=lambda pair: ('БРАТЬ', 'смотреть', 'мало данных', 'нет').index(pair[1]['Вердикт']))
        outlook(scout, topic, described, lambda name: sides(name, videos, ok, topic, r, sellers))
        for part in (niches, micro):    # столбцы Excel берутся из первой строки
            if any('Срок жизни' in row or 'Запас тем' in row for row in part):
                for row in part:
                    row.setdefault('Срок жизни', '')
                    row.setdefault('Запас тем', '')

    best_video: dict[str, Video] = {}
    kw_by_ch: dict[str, set] = {}
    for v in videos:
        if v.channel_id not in best_video or v.views > best_video[v.channel_id].views:
            best_video[v.channel_id] = v
        kw_by_ch.setdefault(v.channel_id, set()).add(v.keyword)

    def chan_row(c: Channel):
        s, bv = stats[c.id], best_video.get(c.id)
        return {
            "Канал": c.name, "Свежий растущий": (breakouts[c.id] or ("", ""))[1],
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
    rising = [c for c in ok.values() if breakouts[c.id]]
    for kw in keywords:   # у ожившего старого канала хиты ещё не сверялись с темой
        learn_hits(kw, [c for c in rising if kw in kw_by_ch[c.id]], 'micro')
    matched = {c.id: on_topic(c, sorted(kw_by_ch[c.id])) for c in rising}

    def topic_hit(c):
        return lambda u: any(topic.has(kw, u["id"]) for kw in kw_by_ch[c.id])

    fresh = sorted(rising,
                   key=lambda c: (matched[c.id] == 0, c.id in sellers, KINDS.index(breakouts[c.id][0]), -(views_per_day(c, r) or 0)))
    fresh_rows = [{**chan_row(c), **breakout_row(c, r, breakouts[c.id]),
                   "Продаёт товары": "похоже, да" if c.id in sellers else "",
                   "Хитов по теме": matched[c.id], "_Хиты": top_hits(c, first=topic_hit(c))} for c in fresh]
    for row in fresh_rows:
        if row["Хитов по теме"] == 0:   # взлетел на другом: ни в одну нишу запроса не засчитывается
            row.update({"Ниши": "", "_Запросы": []})
    new = unlabelled(scout, fresh_rows)     # описания для каталога -- на то, что осталось от предела денег
    if new:
        progress(96, f'Описываю найденные каналы: {len(new)}')
        label_rows(scout, topic, new)
    # Остальные списки -- только молодые каналы. Старые и крупные учитываются лишь в вердикте ниши
    # (пункты «нет суперконкуренции» и «старые набирают»), но в таблицы и галерею не попадают.
    if topic.cost:      # здесь все платные вопросы уже заданы
        progress(97, f'Проверка темы через DeepSeek: ${topic.cost:.4f}')
        if topic.guessed:
            progress(97, f'ИИ проверил названий: {topic.checked}, ещё {len(topic.guessed)} проверены по словам '
                         f'(предел ${MAX_COST_USD} за поиск). Меньше тем за раз — точнее ответ.')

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
                if not own(o["title"]) if lang.russian else alien(video_language(o)):
                    continue  # хиты того же канала на другом языке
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
                    "Подписчики канала": ok[cid].subs, "Ссылка на канал": ok[cid].url,
                    "Просм. на подписчика": round(o["views"] / ok[cid].subs, 1) if ok[cid].subs else None,
                    "Ссылка на видео": f"https://www.youtube.com/watch?v={o['id']}", "Превью": thumb(o["id"]),
                })
    outlier_rows.sort(key=lambda x: (x["Ниша"], -(x["Просм./день"] or 0), -(x["× к медиане канала"] or 0)))

    video_rows = [{"Ниша": v.keyword, "Источник": v.source, "Название": v.title, "Просмотры": v.views,
                   "Длительность, мин": round(v.duration / 60), "Канал": v.channel,
                   "Подписчики канала": ok[v.channel_id].subs if v.channel_id in ok else None,
                   "Ссылка на видео": v.url, "Превью": thumb(v.id)}
                  for v in sorted(videos, key=lambda v: -v.views) if v.channel_id in young]


    return [("Ниши", niches), ("Микрониши", micro), ("Свежие растущие", fresh_rows), ("Выстрелившие видео", outlier_rows),
            ("Все каналы", chan_rows), ("Видео", video_rows)]
