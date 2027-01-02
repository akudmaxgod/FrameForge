"""Channel numbers over time: growth between searches and the user's own watch list."""
import json
import re
from datetime import date, datetime, timedelta
from threading import Lock
from urllib.parse import quote, urlsplit

from ..db import dump, now
from ..domain import DomainError
from .niche_finder import Rules, breakout_row
from .digest import similar, week, week_videos
from .youtube import WEB_LIMIT, YDL_OPTS, load_channels, restore_titles
from .breakout import find_breakout, long_uploads, top_hits, video_age

MAX_WATCHED = 100
COMPARE_DAYS = 30      # growth is measured from the oldest record of this period
NEW_DAYS = 14
CHANNEL_ID = re.compile(r'UC[A-Za-z0-9_-]{22}')
HOSTS = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'}


def channel_of(row):
    found = CHANNEL_ID.search(row.get('Ссылка на канал') or '')
    return found.group() if found else None


def add_growth(conn, rows):
    """Compare every channel with its earlier record, then remember today's numbers."""
    today = date.today()
    for row in rows:
        row.update({'Подписчиков в день': None, 'Просмотров в день': None, 'Рост за, дн.': None})
        channel, subs, views = channel_of(row), row.get('Подписчики'), row.get('Просмотров всего')
        if not channel:
            continue
        old = conn.execute('SELECT day,subs,views FROM niche_channel_days WHERE channel_id=? AND day<? AND day>=? '
                           'ORDER BY day LIMIT 1', (channel, today.isoformat(),
                                                    (today - timedelta(days=COMPARE_DAYS)).isoformat())).fetchone()
        if old:
            days = (today - date.fromisoformat(old[0])).days
            row['Рост за, дн.'] = days
            if subs is not None and old[1] is not None:
                row['Подписчиков в день'] = round((subs - old[1]) / days, 1)
            if views is not None and old[2] is not None:
                row['Просмотров в день'] = round((views - old[2]) / days)
        if subs is not None or views is not None:
            conn.execute('INSERT OR REPLACE INTO niche_channel_days(channel_id,day,subs,views) VALUES(?,?,?,?)',
                         (channel, today.isoformat(), subs, views))


def local_day(stamp):
    """The user's own date of a stored UTC moment: at night they differ."""
    return datetime.fromisoformat(stamp).astimezone().date() if stamp else date.min


def page_of(text):
    """A YouTube page address built from the user's link or @name; nothing else is ever opened."""
    text = text.strip()
    if CHANNEL_ID.fullmatch(text):
        return 'https://www.youtube.com/channel/' + text
    if re.fullmatch(r'@[\w.-]{2,60}', text):
        return 'https://www.youtube.com/' + quote(text, safe='@') + '/videos'
    link = urlsplit(text if '://' in text else 'https://' + text)
    if link.scheme not in ('http', 'https') or link.hostname not in HOSTS:
        return None
    parts = [part for part in link.path.split('/') if part]
    if link.hostname == 'youtu.be' and parts:
        return 'https://www.youtube.com/watch?v=' + quote(parts[0])
    if parts[:1] == ['watch']:
        video = re.search(r'(?:^|&)v=([A-Za-z0-9_-]{11})', link.query)
        return 'https://www.youtube.com/watch?v=' + video.group(1) if video else None
    if parts[:1] == ['shorts'] and len(parts) > 1:
        return 'https://www.youtube.com/watch?v=' + quote(parts[1])
    if parts[:1] in (['channel'], ['c'], ['user']) and len(parts) > 1:
        return f'https://www.youtube.com/{parts[0]}/{quote(parts[1], safe="%")}/videos'
    return 'https://www.youtube.com/' + quote(parts[0], safe='@%') + '/videos' if parts and parts[0][0] == '@' else None


def find_channel(text):
    """Channel id by a link to the channel or to any of its videos."""
    page = page_of(text)
    if not page:
        return None
    ready = CHANNEL_ID.search(page)
    if ready:
        return ready.group()
    import yt_dlp
    with yt_dlp.YoutubeDL({**YDL_OPTS, 'playlistend': 1}) as reader:
        found = str((reader.extract_info(page, download=False) or {}).get('channel_id') or '')
    return found if CHANNEL_ID.fullmatch(found) else None


def describe(channel, rules):
    fresh = [u for u in long_uploads(channel) if u.get('published') and video_age(u) <= NEW_DAYS]
    best = max(fresh, key=lambda u: u.get('views') or 0, default=None)
    row = breakout_row(channel, rules, find_breakout(channel, rules))
    return {**row, 'Канал': channel.name, 'Подписчики': channel.subs, 'Возраст, дн.': channel.age_days,
            'Просмотров всего': channel.total_views, 'Видео на канале': channel.video_count,
            'Роликов за 14 дней': len(fresh) if any(u.get('published') for u in channel.uploads) else None,
            'Лучший за 14 дней': best and best['title'], 'Его просмотры': best and best['views'],
            'Ссылка на видео': 'https://www.youtube.com/watch?v=' + best['id'] if best else '',
            'Ссылка на канал': channel.url, '_Хиты': top_hits(channel), '_Неделя': week_videos(channel)}


def own_titles(channels):
    """Pages of YouTube show some titles translated: videos of the week get the words of their authors."""
    rows = [video for channel, row in channels if channel.data_source == 'web' for video in row['_Неделя'] or ()]
    ids = {video['Ссылка на видео'].rsplit('=', 1)[-1]: video for video in rows}
    for identity, title in restore_titles({i: video['Название'] for i, video in ids.items()}).items():
        ids[identity]['Название'] = title


class WatchList:
    def __init__(self, service, catalog=None):
        self.service, self.db, self.catalog, self.busy = service, service.db, catalog, Lock()

    def list(self):
        rows = self.db.all('SELECT * FROM niche_watch ORDER BY added_at DESC, rowid DESC')
        today = date.today()
        channels = [{**json.loads(row['row_json']), '_id': row['channel_id'], '_Обновлено': row['updated_at']} for row in rows]
        return {'channels': channels, 'week': week(channels), 'similar': similar(self.db, {row['channel_id'] for row in rows}),
                # A channel starred in the catalogue has no videos of the week yet.
                'stale': any(local_day(row['_Обновлено']) < today or '_Неделя' not in row for row in channels)}

    def _load(self, ids):
        key = self.service.settings().get('niche_api_key', '')
        channels, missing = load_channels(ids, key)
        rows = [describe(c, Rules()) for c in channels]
        own_titles(zip(channels, rows))
        with self.db.transaction() as conn:
            add_growth(conn, rows)
            for row in rows:
                conn.execute('UPDATE niche_watch SET row_json=?,updated_at=? WHERE channel_id=?',
                             (dump(row), now(), channel_of(row)))
            # A closed channel keeps its last numbers. When nothing at all has loaded, it is the network to blame.
            for channel in missing if rows else ():
                old = conn.execute('SELECT row_json FROM niche_watch WHERE channel_id=?', (channel,)).fetchone()
                if old:
                    conn.execute('UPDATE niche_watch SET row_json=?,updated_at=? WHERE channel_id=?',
                                 (dump({'_Неделя': [], **json.loads(old[0]), 'Сейчас': 'недоступен'}), now(), channel))
        return rows

    def _exclusive(self, action):
        if not self.busy.acquire(blocking=False):
            raise DomainError('Список каналов уже обновляется.', 409)
        try:
            return action()
        finally:
            self.busy.release()

    def add(self, data):
        text = data.get('channel')
        if not isinstance(text, str) or not 2 <= len(text.strip()) <= 300:
            raise DomainError('Вставьте ссылку на канал или на его ролик.')
        return self._exclusive(lambda: self._add(text))

    def _add(self, text):
        try:
            channel = find_channel(text)
        except Exception:  # yt-dlp raises its own types; the text may contain the address only
            channel = None
        if not channel:
            raise DomainError('Канал не найден. Вставьте ссылку на канал YouTube, на его ролик или @имя.')
        if self.db.one('SELECT channel_id FROM niche_watch WHERE channel_id=?', (channel,)):
            return self.list()
        if self.db.one('SELECT COUNT(*) AS n FROM niche_watch')['n'] >= MAX_WATCHED:
            raise DomainError(f'Следить можно не больше чем за {MAX_WATCHED} каналами. Уберите лишние.')
        known = self.catalog and self.catalog.row(channel)
        with self.db.transaction() as conn:
            conn.execute('INSERT INTO niche_watch(channel_id,added_at,updated_at,row_json) VALUES(?,?,?,?)',
                         (channel, now(), known[1] if known else '', dump(known[0]) if known else '{}'))
        if known:   # the search has loaded this channel already: the star must not wait for YouTube
            return self.list()
        rows = []
        try:
            rows = self._load([channel])
        finally:
            if not rows:
                self.remove({'id': channel})
        if not rows:
            raise DomainError('YouTube не отдал данные канала. Попробуйте ещё раз.', 502)
        return self.list()

    def remove(self, data):
        with self.db.transaction() as conn:
            conn.execute('DELETE FROM niche_watch WHERE channel_id=?', (str(data.get('id')),))
        return self.list()

    def refresh(self):
        def work():
            ids = [row['channel_id'] for row in self.db.all('SELECT channel_id FROM niche_watch ORDER BY updated_at')]
            done = len(self._load(ids)) if ids else 0
            message = f'Обновлено каналов: {done} из {len(ids)}.'
            if done < len(ids):
                message += (f' Без ключа YouTube за раз обновляется до {WEB_LIMIT} каналов.'
                            if len(ids) > WEB_LIMIT and not self.service.settings().get('niche_api_key')
                            else ' Остальные каналы закрыты или YouTube их не отдал.')
            return {**self.list(), 'message': message}
        return self._exclusive(work)
