"""Persistence and worker lifecycle for YouTube niche research."""
from hashlib import sha256
import json
import os
import re
import traceback
from threading import Event, Lock, Thread
from urllib.request import Request, urlopen

from ..db import dump, now, uid
from ..domain import DomainError
from .microniches import make_scout
from .verdict import make_judge
from .watch import WatchList, add_growth
from .niche_finder import SEED_KEYWORDS, SearchUnavailable, YouTubeAPI, analyze, suggest_queries, write_xlsx

VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}')
NUMBERS = {'per_query': (40, 1, 200), 'expand': (5, 0, 20), 'min_duration': (10, 1, 180),
           'max_age': (120, 1, 3650), 'young_days': (365, 1, 3650), 'min_subs': (10_000, 0, 10_000_000),
           'hit_max_age': (180, 1, 3650), 'workers': (3, 1, 6), 'history_pages': (4, 1, 10)}


class Cancelled(Exception):
    pass


class NicheJobs:
    def __init__(self, service, runner=None):
        self.service = service
        self.db = service.db
        self.root = service.root / 'niches'
        self.runner = runner or self._analyze
        self.watch = WatchList(service)
        self.lock = Lock()
        self.active = {}
        self.suggestion_slot = Lock()
        with self.db.transaction() as conn:
            conn.execute("""UPDATE niche_jobs SET state='error', message=?, updated_at=?
                          WHERE state IN ('queued','running','cancelling')""",
                         ('Поиск прерван перезапуском Mirage.', now()))

    def _analyze(self, words, options, key, progress, check):
        return analyze(words, options, key, progress, check, judge=make_judge(self.service),
                       scout=make_scout(self.service))

    def configured(self):
        key = self.service.settings().get('niche_api_key', '')
        return {'niche_key_configured': bool(key), 'key_suffix': key[-4:] if len(key) > 4 else ''}

    def save_key(self, data):
        key = data.get('key')
        if not isinstance(key, str) or len(key) > 2000 or not key.strip():
            raise DomainError('Введите ключ YouTube Data API.')
        key = key.strip()
        self.service.set_niche_api_key(key)
        try:
            YouTubeAPI(key).check()
        except Exception:
            return {**self.configured(), 'verified': False,
                    'message': 'Ключ сохранён. Проверка не прошла. Проверьте ключ и доступность YouTube Data API.'}
        return {**self.configured(), 'verified': True, 'message': 'Ключ работает и сохранён.'}

    def remove_key(self):
        self.service.set_niche_api_key('')
        return {**self.configured(), 'message': 'Ключ удалён.'}

    def suggest(self, data):
        seed = data.get('seed')
        if not isinstance(seed, str) or not 1 <= len(seed.strip()) <= 150:
            raise DomainError('Введите тему длиной до 150 символов.')
        if not self.suggestion_slot.acquire(blocking=False):
            raise DomainError('Подбор запросов уже идёт.', 409)
        try:
            hints = suggest_queries(seed.strip())
            return {'suggestions': [{'query': query, 'weight': weight} for query, weight in hints if len(query) <= 150][:80],
                    'total': len(hints)}
        finally:
            self.suggestion_slot.release()

    def repeat(self, job):
        previous = self.status(job, results=False)
        return self.start({**previous['options'], 'keywords': previous['keywords']})

    def open_folder(self, job):
        self.status(job, results=False)
        if not re.fullmatch(r'[0-9a-f-]{36}', job):
            raise DomainError('Поиск не найден.', 404)
        folder = self.root / job
        if folder.resolve() != folder or self.root.resolve().parent != self.service.root:
            raise DomainError('Папка результатов недоступна.', 404)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except (AttributeError, OSError):
            raise DomainError('Не удалось открыть папку результатов.', 500) from None
        return {'opened': True}

    def start(self, data):
        words = data.get('keywords', [])
        if not isinstance(words, list) or len(words) > 80 or any(
                not isinstance(word, str) or not 1 <= len(word.strip()) <= 150 for word in words):
            raise DomainError('Введите до 80 запросов длиной до 150 символов.')
        default_search = not words
        words = list(dict.fromkeys(word.strip() for word in words)) or list(SEED_KEYWORDS)
        period = data.get('period', 'month')
        if period not in ('week', 'month', 'year'):
            raise DomainError('Выберите период поиска.')
        options = {'period': period}
        for field, (default, low, high) in NUMBERS.items():
            value = data.get(field, default)
            if type(value) is not int or not low <= value <= high:
                raise DomainError(f'Для {field} допустимо число от {low} до {high}.')
            options[field] = value
        for field in ('allow_ukrainian', 'no_api'):
            value = data.get(field, False)
            if type(value) is not bool:
                raise DomainError(f'Неверный параметр: {field}.')
            options[field] = value
        key = self.service.settings().get('niche_api_key', '')
        with self.lock:
            if self.active:
                raise DomainError('Поиск уже идёт.', 409)
            job = uid()
            stamp = now()
            with self.db.transaction() as conn:
                conn.execute("""INSERT INTO niche_jobs(id,state,keywords,options,created_at,updated_at)
                              VALUES(?,'queued',?,?,?,?)""", (job, dump(words), dump(options), stamp, stamp))
                activity = {'steps': {'search': [0, len(words)]}, 'log': []}
                if default_search:
                    activity['log'].append({'at': stamp, 'message': f'Выбраны широкие темы: {len(words)}.'})
                self._save_activity(conn, job, activity)
            cancelled = self.active[job] = Event()
            Thread(target=self._run, args=(job, words, options, key, cancelled), daemon=True).start()
        return {'job_id': job}

    @staticmethod
    def _save_activity(conn, job, activity):
        conn.execute("INSERT OR REPLACE INTO niche_job_activity(job_id,activity_json) VALUES(?,?)",
                     (job, dump(activity)))

    @staticmethod
    def _activity(conn, job):
        row = conn.execute("SELECT activity_json FROM niche_job_activity WHERE job_id=?", (job,)).fetchone()
        return json.loads(row[0]) if row else {'steps': {}, 'log': []}

    def _state(self, job, state, progress, message, **steps):
        with self.db.transaction() as conn:
            activity = self._activity(conn, job)
            activity['steps'].update(steps)
            self._append_log(activity, message)
            self._save_activity(conn, job, activity)
            conn.execute('UPDATE niche_jobs SET state=?,progress=?,message=?,updated_at=? WHERE id=?',
                         (state, progress, message, now(), job))

    @staticmethod
    def _append_log(activity, message):
        activity['log'] = (activity['log'] + [{'at': now(), 'message': message}])[-600:]

    def clear_log(self, job):
        self.status(job, results=False)
        with self.db.transaction() as conn:
            activity = self._activity(conn, job)
            activity['log'] = []
            self._save_activity(conn, job, activity)
        return {'cleared': True}

    def _run(self, job, words, options, key, cancelled):
        def check():
            if cancelled.is_set():
                raise Cancelled()

        def progress(value, message, **steps):
            with self.lock:
                check()
                self._state(job, 'running', value, message, **steps)

        try:
            progress(0, 'Подготовка поиска')
            sheets = self.runner(words, options, key, progress, check)
            check()
            by_name = dict(sheets)
            with self.db.transaction() as conn:
                for name in ('Свежие растущие', 'Все каналы'):
                    add_growth(conn, by_name.get(name, []))
            folder = self.root / job
            folder.mkdir(parents=True, exist_ok=True)
            temporary = folder / 'export.tmp.xlsx'
            write_xlsx(temporary, sheets)
            with self.lock:
                check()
                temporary.replace(folder / 'export.xlsx')
                with self.db.transaction() as conn:
                    data = dict(sheets)
                    conn.execute('INSERT INTO niche_results(job_id,sheets_json) VALUES(?,?)', (job, dump(data)))
                    activity = self._activity(conn, job)
                    activity['summary'] = self._summary(data)
                    self._append_log(activity, 'Поиск завершён. Таблица Excel готова.')
                    self._save_activity(conn, job, activity)
                    conn.execute("UPDATE niche_jobs SET state='done',progress=100,message='',updated_at=? WHERE id=?",
                                 (now(), job))
        except Cancelled:
            self._state(job, 'cancelled', 0, 'Поиск отменён.')
        except SearchUnavailable:
            self._state(job, 'error', 0, 'YouTube не отвечает на поиск. Проверьте интернет или подождите 10–30 минут: '
                                         'при частых запросах YouTube временно закрывает выдачу.')
        except ImportError:
            self._state(job, 'error', 0, 'Не установлены зависимости поиска ниш. Запустите обновление Mirage.')
        except Exception as error:
            # The text of the error may hold a request address with the key: only its kind and place are shown.
            place = traceback.extract_tb(error.__traceback__)[-1].name
            self._state(job, 'error', 0, 'Не удалось завершить поиск. Проверьте доступность YouTube и повторите. '
                                         f'Причина для разработчика: {type(error).__name__}, {place}.')
        finally:
            with self.lock:
                self.active.pop(job, None)
            (self.root / job / 'export.tmp.xlsx').unlink(missing_ok=True)

    def cancel(self, job):
        with self.lock:
            row = self.status(job, results=False)
            if row['state'] in ('running','queued') and job in self.active:
                self.active[job].set()
                self._state(job, 'cancelling', row['progress'], 'Завершаю текущий запрос…')
        return self.status(job, results=False)

    def status(self, job, results=True):
        row = self.db.one('SELECT * FROM niche_jobs WHERE id=?', (job,))
        if not row:
            raise DomainError('Поиск не найден.', 404)
        self._decode(row)
        if results:
            activity = self.db.one('SELECT activity_json FROM niche_job_activity WHERE job_id=?', (job,))
            row['activity'] = json.loads(activity['activity_json']) if activity else {'steps': {}, 'log': []}
            if row['state'] == 'done':
                saved = self.db.one('SELECT sheets_json FROM niche_results WHERE job_id=?', (job,))
                row['results'] = json.loads(saved['sheets_json'])
        return row

    @staticmethod
    def _decode(row):
        row['keywords'] = json.loads(row['keywords'])
        row['options'] = json.loads(row['options'])

    @staticmethod
    def _summary(sheets):
        sources = sorted({row.get('Данные') for row in sheets.get('Все каналы', []) if row.get('Данные')})
        return {'take': [row['Ниша (запрос)'] for row in sheets.get('Ниши', []) if row.get('Вердикт') == 'БРАТЬ'],
                'micro': [row['Микрониша'] for row in sheets.get('Микрониши', [])],
                'fresh': len(sheets.get('Свежие растущие', [])), 'hits': len(sheets.get('Выстрелившие видео', [])),
                'sources': sources}

    def history(self):
        rows = self.db.all("""SELECT j.*, json_extract(a.activity_json, '$.summary') AS summary
                              FROM niche_jobs j LEFT JOIN niche_job_activity a ON j.id=a.job_id
                              ORDER BY j.created_at DESC, j.rowid DESC LIMIT 100""")
        for row in rows:
            self._decode(row)
            if row['summary']:
                row['summary'] = json.loads(row['summary'])
            elif row['state'] == 'done':
                saved = self.db.one('SELECT sheets_json FROM niche_results WHERE job_id=?', (row['id'],))
                if saved:
                    row['summary'] = self._summary(json.loads(saved['sheets_json']))
                    with self.db.transaction() as conn:
                        activity = self._activity(conn, row['id'])
                        activity['summary'] = row['summary']
                        self._save_activity(conn, row['id'], activity)
        return rows

    def export(self, job):
        if self.status(job, results=False)['state'] != 'done':
            raise DomainError('Excel ещё не готов.', 409)
        path = self.root / job / 'export.xlsx'
        if not path.is_file():
            raise DomainError('Файл Excel не найден.', 404)
        return path.read_bytes()

    def preview(self, video_id):
        if not VIDEO_ID.fullmatch(video_id):
            raise DomainError('Некорректный ID видео.', 400)
        folder = self.root / 'previews'
        path = folder / (sha256(video_id.encode()).hexdigest() + '.jpg')
        if path.is_file():
            return path.read_bytes()
        try:
            request = Request(f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg')
            with urlopen(request, timeout=12) as response:
                data = response.read(2_000_001)
        except OSError:
            raise DomainError('Превью недоступно.', 502) from None
        if not data.startswith(b'\xff\xd8') or len(data)>2_000_000:
            raise DomainError('Превью недоступно.', 502)
        folder.mkdir(parents=True, exist_ok=True)
        temporary=folder/(uid()+'.tmp')
        try:
            temporary.write_bytes(data)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        return data
