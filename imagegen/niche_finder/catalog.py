"""The user's own base of channels that took off: every search adds to it, nothing found is lost."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from ..db import dump, now
from ..domain import DomainError
from .formats import LABEL_BATCH, SHEET_COVERS, google_reason, label_channels, look_at_covers
from .translation import reason
from .verdict import REPEAT_HITS
from .watch import channel_of, local_day

MAX_SHOWN = 3000
MAX_DESCRIBED = 60     # channels per press of the button: two sheets of covers, a fraction of a cent
MAX_QUERIES = 12
MAX_SEARCHES = 8       # last searches that have found the channel
LABELS = ('format', 'theme', 'about')
# Columns that belong to one search and mean nothing in the common list.
OF_SEARCH = ('Ниши', 'Хитов по теме', 'Лучшее видео в выдаче', 'Его просмотры', 'Ссылка на видео', 'Свежий растущий',
             'Формат', 'Тема', 'О канале')


def labels_of(row):
    return {'format': row.get('Формат') or '', 'theme': row.get('Тема') or '', 'about': row.get('О канале') or ''}


def cover_id(row):
    """The video whose cover stands for the channel: its best hit."""
    for hit in row.get('_Хиты') or ():
        found = parse_qs(urlsplit(hit.get('Ссылка на видео') or '').query).get('v')
        if found:
            return found[0]
    return None


def _payload(row):
    return {'name': row.get('Канал') or '', 'videos': [(hit.get('Название') or '')[:120] for hit in row.get('_Хиты') or ()]}


class Catalog:
    def __init__(self, service, preview):
        """preview(video_id) -> JPEG bytes of its cover."""
        self.service, self.db, self.preview = service, service.db, preview
        self.slot, self.filling, self.filled = Lock(), Lock(), False

    def remember(self, conn, rows, language, stamp, job=None):
        """Add the channels of a search or refresh them. Descriptions made earlier are kept."""
        for row in rows:
            channel = channel_of(row)
            if not channel or not row.get('Тип'):
                continue
            old = conn.execute('SELECT row_json,updated_at,format,theme,about FROM niche_channels WHERE channel_id=?',
                               (channel,)).fetchone()
            queries, fresh, jobs = row.get('_Запросы') or [], labels_of(row), [job] if job else []
            if old:
                saved = json.loads(old[0])
                queries = list(dict.fromkeys([*queries, *saved.get('_Запросы', [])]))
                jobs = list(dict.fromkeys([*jobs, *saved.get('_Поиски', [])]))
                if not fresh['format']:
                    fresh = dict(zip(LABELS, old[2:]))
            kept = {key: value for key, value in row.items() if key not in OF_SEARCH}
            conn.execute("""INSERT INTO niche_channels(channel_id,language,row_json,format,theme,about,covers_json,found_at,updated_at)
                            VALUES(?,?,?,?,?,?,NULL,?,?) ON CONFLICT(channel_id) DO UPDATE SET language=excluded.language,
                            row_json=excluded.row_json,format=excluded.format,theme=excluded.theme,about=excluded.about,
                            updated_at=excluded.updated_at""",
                         (channel, row.get('_Язык') or language,
                          dump({**kept, '_Запросы': queries[:MAX_QUERIES], '_Поиски': jobs[:MAX_SEARCHES]}),
                          *(fresh[key] for key in LABELS), stamp, stamp))

    def _fill(self):
        """Channels of the searches made before the catalogue existed; once per start and only into an empty one."""
        with self.filling:
            if self.filled:
                return
            if not self.db.one('SELECT channel_id FROM niche_channels LIMIT 1'):
                jobs = self.db.all("""SELECT j.id,j.options,j.updated_at FROM niche_jobs j JOIN niche_results r ON r.job_id=j.id
                                      WHERE j.state='done' ORDER BY j.created_at,j.rowid""")
                for job in jobs:
                    saved = self.db.one('SELECT sheets_json FROM niche_results WHERE job_id=?', (job['id'],))
                    rows = json.loads(saved['sheets_json']).get('Свежие растущие', [])
                    with self.db.transaction() as conn:
                        self.remember(conn, rows, json.loads(job['options']).get('language', 'ru'), job['updated_at'],
                                      job['id'])
            self.filled = True

    def described(self):
        """Ids of the channels a search need not pay for again."""
        return {row['channel_id'] for row in self.db.all("SELECT channel_id FROM niche_channels WHERE format<>''")}

    def row(self, channel):
        """(numbers, date) of a channel for the picked list, or None."""
        found = self.db.one('SELECT row_json,updated_at FROM niche_channels WHERE channel_id=?', (channel,))
        return (json.loads(found['row_json']), found['updated_at']) if found else None

    def _keys(self):
        from ..material_search.ai_stock import api_key
        return api_key(self.service), (self.service.settings().get('google_api_key') or '').strip()

    def list(self):
        self._fill()
        deepseek, google = self._keys()
        today, channels, waiting = date.today(), [], 0
        for saved in self.db.all('SELECT * FROM niche_channels ORDER BY updated_at DESC, rowid DESC LIMIT ?', (MAX_SHOWN,)):
            row = json.loads(saved['row_json'])
            covers = json.loads(saved['covers_json']) if saved['covers_json'] else None
            if row.get('Возраст, дн.') is not None:      # the channel has grown older since the search
                row['Возраст, дн.'] += max((today - local_day(saved['updated_at'])).days, 0)
            channels.append({**row, '_id': saved['channel_id'], '_Язык': saved['language'], '_Формат': saved['format'],
                             '_Тема': saved['theme'], '_О канале': saved['about'], '_Обложки': covers or None,
                             '_Стабильно': (row.get('Роликов-хитов') or 0) >= REPEAT_HITS,
                             '_Найден': saved['found_at'], '_Обновлено': saved['updated_at']})
            channels[-1]['_Ждёт'] = bool(deepseek and not saved['format'] or google and covers is None)
            waiting += channels[-1]['_Ждёт']
        return {'channels': channels, 'waiting': waiting, 'portion': MAX_DESCRIBED,
                'ai': {'labels': bool(deepseek), 'covers': bool(google)}}

    def describe(self, search=None):
        """Fill in what is missing for the next portion of channels, or of those of one search: by the user's button only."""
        if search is not None and not isinstance(search, str):
            raise DomainError('Поиск не найден.', 404)
        deepseek, google = self._keys()
        if not deepseek and not google:
            raise DomainError('Для описаний нужен ключ DeepSeek, для проверки обложек — ключ Google. Добавьте их в настройках.')
        if not self.slot.acquire(blocking=False):
            raise DomainError('Каналы уже описываются.', 409)
        try:
            rows = self.db.all("""SELECT channel_id,row_json,format,covers_json FROM niche_channels
                                  WHERE (? AND format='') OR (? AND covers_json IS NULL)
                                  ORDER BY updated_at DESC, rowid DESC""", (bool(deepseek), bool(google)))
            todo = [(row, json.loads(row['row_json'])) for row in rows]
            todo = [pair for pair in todo if search is None or search in pair[1].get('_Поиски', ())][:MAX_DESCRIBED]
            labels = [pair for pair in todo if deepseek and not pair[0]['format']]
            covers = [pair for pair in todo if google and pair[0]['covers_json'] is None]
            parts = [(self._label, deepseek, labels[n:n + LABEL_BATCH]) for n in range(0, len(labels), LABEL_BATCH)]
            parts += [(self._look, google, covers[n:n + SHEET_COVERS]) for n in range(0, len(covers), SHEET_COVERS)]
            with ThreadPoolExecutor(max_workers=4) as executor:
                problems = [text for text in executor.map(lambda part: part[0](part[1], part[2]), parts) if text]
        finally:
            self.slot.release()
        if parts and len(problems) == len(parts):
            raise DomainError(f'Описать каналы не удалось: {"; ".join(dict.fromkeys(problems))}.', 502)
        result = self.list()
        message = 'Описания дополнены.' if parts else 'Все каналы уже описаны.'
        if problems:
            message = f'Описана только часть каналов: {"; ".join(dict.fromkeys(problems))}.'
        elif left := sum(row['_Ждёт'] and (search is None or search in row.get('_Поиски', ())) for row in result['channels']):
            message += f' Осталось каналов: {left}.'
        return {**result, 'message': message}

    def _label(self, key, part):
        from ..material_search.ai_stock import make_sdk
        try:
            ready, _ = label_channels(make_sdk(key).with_options(timeout=60), [_payload(row) for _, row in part])
        except Exception as error:
            return reason(error)
        with self.db.transaction() as conn:
            for n, label in ready.items():
                conn.execute('UPDATE niche_channels SET format=?,theme=?,about=? WHERE channel_id=?',
                             (*(label[name] for name in LABELS), part[n][0]['channel_id']))
        return '' if ready else 'DeepSeek прислал непонятный ответ'

    def _look(self, key, part):
        def load(pair):
            video = cover_id(pair[1])
            try:
                return self.preview(video) if video else None
            except DomainError:
                return None
        with ThreadPoolExecutor(max_workers=8) as executor:
            pictures = list(executor.map(load, part))
        if not any(pictures):
            return 'обложки с YouTube не загрузились'
        try:
            seen = look_at_covers(key, self.service.settings().get('google_text_model') or 'gemini-3.1-flash-lite', pictures)
        except Exception as error:
            return google_reason(error)
        with self.db.transaction() as conn:
            for n, (saved, _) in enumerate(part):    # {} : the cover is gone, there is nothing to ask about again
                conn.execute('UPDATE niche_channels SET covers_json=? WHERE channel_id=?',
                             (dump(seen.get(n, {})), saved['channel_id']))
        return ''
