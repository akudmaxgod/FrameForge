"""A week of the watched channels: what took off, what did not, and which channels are worth watching next."""
import statistics
from collections import Counter
from datetime import date

from .breakout import MIN_BASE, USUAL_FLOOR, YOUNG_VIDEO_DAYS, long_uploads, maturity
from .formats import OTHER
from .languages import LANGUAGES, detect

WEEK = 7
BASE_VIDEOS = 20       # earlier videos that show what is usual for the channel now
HIT_TIMES, MISS_TIMES = 2, .5
MIN_HIT = 1000         # below it «twice the usual» is still nobody
MAX_SIMILAR = 5
SIMILAR_POOL = 1500    # newest channels of the catalogue that are looked through
HIT, MISS, EARLY, USUAL, UNKNOWN = 'выстрелил', 'не пошёл', 'рано судить', 'как обычно', 'не с чем сравнить'


def _age(day):
    return (date.today() - date.fromisoformat(day)).days


def _day(upload):
    """The day of the video; without a YouTube key it is known roughly, from «3 days ago»."""
    return (upload.get('published') or upload.get('about') or '')[:10]


def judge(views, age, usual):
    """(what has become of the video, how many times it differs from the usual one)."""
    if not usual:
        return UNKNOWN, None
    # A video of three days is compared with what it is on the way to, not with what older ones have already got.
    times = views / (maturity(age) if age >= YOUNG_VIDEO_DAYS else 1) / usual
    if times >= HIT_TIMES and views >= MIN_HIT:
        return HIT, round(times, 1)
    if age < YOUNG_VIDEO_DAYS:
        return EARLY, None
    return (MISS if times <= MISS_TIMES else USUAL), round(times, 2)


def week_videos(channel):
    """Videos of the last seven days with a judgement; None when the dates are unknown."""
    uploads = long_uploads(channel)
    if not any(map(_day, uploads)):
        return None
    recent = [u for u in uploads if _day(u) and _age(_day(u)) < WEEK]
    ids = {u['id'] for u in recent}
    base = [u.get('views') or 0 for u in uploads if u['id'] not in ids][:BASE_VIDEOS]
    usual = max(int(statistics.median(base)), USUAL_FLOOR) if len(base) >= MIN_BASE else None
    result = []
    for upload in recent:
        views = upload.get('views') or 0
        if not views and not upload.get('duration'):      # announced, not released yet
            continue
        verdict, times = judge(views, max(_age(_day(upload)), 0), usual)
        result.append({'Название': upload['title'], 'Просмотры': views, 'Дата': _day(upload), 'Итог': verdict,
                       'Раз к обычному': times, 'Ссылка на видео': 'https://www.youtube.com/watch?v=' + upload['id']})
    return result


def _stems(title):
    language = LANGUAGES.get(detect(title) or 'en')
    return language.stems(title) if language else set()


def shared(videos):
    """The same subject on different channels within a week: a sign that it is in demand right now."""
    known = [(video, _stems(video['Название'])) for video in videos]
    often = Counter(stem for _, stems in known for stem in stems)
    # A word of every third title is the niche itself, not a subject.
    common = {stem for stem, n in often.items() if n > max(3, len(known) / 3)}
    groups, taken = [], set()
    for n, (video, stems) in enumerate(known):
        if n in taken:
            continue
        near = [m for m, (other, more) in enumerate(known) if m != n and m not in taken
                and other['_id'] != video['_id'] and len((stems & more) - common) >= 2]
        if near:
            taken.update([n, *near])
            groups.append([video, *(known[m][0] for m in near)])
    return sorted(groups, key=lambda group: -sum(video['Просмотры'] for video in group))[:3]


def week(channels):
    """channels: rows of the watch list -> what the user reads instead of opening every channel."""
    videos, quiet, unknown = [], [], []
    for row in channels:
        own = row.get('_Неделя')
        name = row.get('Канал') or 'Канал без названия'
        if own is None:
            unknown.append(name)
            continue
        fresh = [video for video in own if _age(video['Дата']) < WEEK]      # the row may be a few days old
        videos += [{**video, 'Канал': name, '_id': row['_id']} for video in fresh]
        if not fresh and row.get('Сейчас') != 'недоступен':
            quiet.append(name)
    order = {HIT: 0, USUAL: 1, UNKNOWN: 2, EARLY: 3, MISS: 4}
    videos.sort(key=lambda video: (order[video['Итог']], -(video['Раз к обычному'] or 0), -video['Просмотры']))
    return {'videos': videos, 'shared': shared(videos), 'quiet': quiet, 'unknown': unknown}


def similar(db, watched):
    """Channels of the user's own catalogue that are close to the watched ones. Costs nothing: they are found already."""
    import json
    if not watched:
        return []
    rows = db.all('SELECT channel_id,format,theme,language,row_json FROM niche_channels ORDER BY updated_at DESC LIMIT ?', (SIMILAR_POOL,))
    ours = [(row, set(json.loads(row['row_json']).get('_Запросы') or ())) for row in rows if row['channel_id'] in watched]
    labels = {(row['format'], row['theme'], row['language']) for row, _ in ours if row['format'] and row['theme'] not in ('', OTHER)}
    queries = set().union(*(own for _, own in ours))
    found = []
    for row in rows:
        if row['channel_id'] in watched:
            continue
        data = json.loads(row['row_json'])
        if data.get('Тип') not in ('взлетел', 'ожил') or data.get('Продаёт товары'):
            continue
        same = queries & set(data.get('_Запросы') or ())
        alike = (row['format'], row['theme'], row['language']) in labels
        if same or alike:
            why = '; '.join(filter(None, (same and f'найден по запросу «{min(same)}»', alike and f'{row["format"]}, тема: {row["theme"]}')))
            found.append((bool(same) + alike, data.get('Просм./день с запуска') or 0, {
                '_id': row['channel_id'], 'Канал': data.get('Канал') or '', 'Почему': why, 'Подписчики': data.get('Подписчики'),
                'Ссылка на канал': 'https://www.youtube.com/channel/' + row['channel_id']}))
    found.sort(key=lambda item: item[:2], reverse=True)
    return [item for *_, item in found[:MAX_SIMILAR]]
