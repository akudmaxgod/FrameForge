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
from ..style_study.study import Studies
from .catalog import Catalog
from .explore import Explorer, title_of
from .markets import Markets
from .microniches import make_scout
from .verdict import make_judge
from .watch import WatchList, add_growth
from .languages import CYR, LANGUAGES
from .niche_finder import analyze, write_xlsx
from .queries import group_queries, suggest_queries
from .translation import MAX_TITLES, reason, translate_queries, translate_titles
from .youtube import SearchUnavailable, YouTubeAPI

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
        self.catalog = Catalog(service, self.preview)
        self.watch = WatchList(service, self.catalog)
        self.explorer = Explorer(service, self.catalog)
        self.markets = Markets(service)
        self.studies = Studies(service, self.preview)
        self.lock = Lock()
        self.active = {}
        self.suggestion_slot = Lock()
        self.titles_slot = Lock()
        with self.db.transaction() as conn:
            conn.execute("""UPDATE niche_jobs SET state='error', message=?, updated_at=?
                          WHERE state IN ('queued','running','cancelling')""",
                         ('Поиск прерван перезапуском Mirage.', now()))

    def _analyze(self, words, options, key, progress, check):
        scout = make_scout(self.service, LANGUAGES[options.get('language', 'ru')])
        if scout:
            scout.described = self.catalog.described()
        return analyze(words, options, key, progress, check, judge=make_judge(self.service), scout=scout)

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
        language = self._language(data)
        if not self.suggestion_slot.acquire(blocking=False):
            raise DomainError('Подбор запросов уже идёт.', 409)
        try:
            if not language.russian and CYR.search(seed):
                seed = self._translate([seed.strip()], language)[0]
            return {'suggestions': group_queries(seed, suggest_queries(seed.strip(), language=language), language),
                    'seed': seed.strip()}
        finally:
            self.suggestion_slot.release()

    def translate(self, data):
        language, words = self._language(data), self._words(data)
        foreign = [word for word in words if CYR.search(word)]
        if language.russian or not foreign:
            return {'keywords': words}
        ready = dict(zip(foreign, self._translate(foreign, language)))
        return {'keywords': list(dict.fromkeys(ready.get(word, word) for word in words))}

    def translate_titles(self, job):
        """Russian translations of the found titles; they are kept with the search."""
        saved = self.status(job)
        language = LANGUAGES[saved['options'].get('language', 'ru')]
        if saved['state'] != 'done' or language.russian:
            raise DomainError('Переводить нечего.')
        ready = saved['activity'].get('titles', {})
        wanted = [title for title in self._titles(saved['results']) if title not in ready][:MAX_TITLES]
        if wanted:
            if not self.titles_slot.acquire(blocking=False):
                raise DomainError('Названия уже переводятся.', 409)
            try:
                fresh = translate_titles(self.service, wanted, language)
            except Exception as error:
                raise DomainError(f'Перевести не удалось: {reason(error)}.', 502) from None
            finally:
                self.titles_slot.release()
            if fresh is None:
                raise DomainError('Для перевода нужен ключ DeepSeek.')
            with self.db.transaction() as conn:
                activity = self._activity(conn, job)
                ready = activity['titles'] = {**activity.get('titles', {}), **fresh}
                self._save_activity(conn, job, activity)
        return {'titles': ready}

    @staticmethod
    def _titles(sheets):
        """What the user sees first goes first."""
        def inner(name, field):
            return [item.get('Название') for row in sheets.get(name, []) for item in row.get(field) or []]
        found = inner('Микрониши', '_Доказательства') + inner('Ниши', '_Доказательства')
        found += [idea for row in sheets.get('Микрониши', []) for idea in (row.get('Идеи роликов') or '').split('\n')]
        found += inner('Свежие растущие', '_Хиты')
        found += [row.get('Название') for row in sheets.get('Выстрелившие видео', [])]
        found += [row.get('Лучшее видео в выдаче') for row in sheets.get('Все каналы', [])]
        return [title for title in dict.fromkeys(found) if title and not CYR.search(title)]

    def _translate(self, words, language):
        try:
            ready = translate_queries(self.service, words, language)
        except Exception as error:
            raise DomainError(f'Перевести не удалось: {reason(error)}. Можно вписать запросы {language.where} самому.',
                              502) from None
        if ready is None:
            raise DomainError(f'Напишите запросы {language.where} сами: для перевода нужен ключ DeepSeek.')
        return ready

    @staticmethod
    def _words(data):
        words = data.get('keywords', [])
        if not isinstance(words, list) or len(words) > 80 or any(
                not isinstance(word, str) or not 1 <= len(word.strip()) <= 150 for word in words):
            raise DomainError('Введите до 80 запросов длиной до 150 символов.')
        return list(dict.fromkeys(word.strip() for word in words))

    @staticmethod
    def _language(data):
        code = data.get('language', 'ru')
        if not isinstance(code, str) or code not in LANGUAGES:
            raise DomainError('Выберите язык роликов из списка.')
        return LANGUAGES[code]

    def repeat(self, job):
        previous = self.status(job, results=False)
        if previous['options'].get('kind') == 'find':
            return self.explore(previous['options'])
        if previous['options'].get('kind') == 'markets':
            return self.check_markets(previous['options'])
        if previous['options'].get('kind') == 'style':
            return self.study(previous['options'])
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
        words = self._words(data)
        default_search = not words
        language = self._language(data)
        if not language.russian and any(CYR.search(word) for word in words):
            raise DomainError(f'Запросы написаны по-русски, а ролики ищем {language.where}. Нажмите «Перевести запросы».')
        words = words or list(language.seeds)
        period = data.get('period', 'month')
        if period not in ('week', 'month', 'year'):
            raise DomainError('Выберите период поиска.')
        options = {'period': period, 'language': language.code}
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
        return self._launch(words, options, [f'Выбраны широкие темы: {len(words)}.'] if default_search else [])

    def explore(self, data):
        """Channels by a chosen format, theme and language, without the user's own queries."""
        if self.active:
            raise DomainError('Поиск уже идёт.', 409)
        options = self.explorer.options(data)
        names = [title_of(form, theme) for form in options['formats'] for theme in options['themes']]
        return self._launch(names, options, [])

    def check_markets(self, data):
        """Is a picked channel's format or a found niche watched in other languages and how many make it there."""
        if self.active:
            raise DomainError('Поиск уже идёт.', 409)
        options, name = self.markets.options(data)
        return self._launch([name], options, [])

    def study(self, data):
        """How the videos of a picked channel are made."""
        if self.active:
            raise DomainError('Поиск уже идёт.', 409)
        options, name = self.studies.options(data)
        return self._launch([name], options, [])

    def _launch(self, words, options, notes):
        key = self.service.settings().get('niche_api_key', '')
        with self.lock:
            if self.active:
                raise DomainError('Поиск уже идёт.', 409)
            job = uid()
            stamp = now()
            with self.db.transaction() as conn:
                conn.execute("""INSERT INTO niche_jobs(id,state,keywords,options,created_at,updated_at)
                              VALUES(?,'queued',?,?,?,?)""", (job, dump(words), dump(options), stamp, stamp))
                activity = {'steps': {'search': [0, len(words)]}, 'log': [{'at': stamp, 'message': note} for note in notes]}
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
            special = {'find': self.explorer.run, 'markets': self.markets.run, 'style': self.studies.run}.get(options.get('kind'))
            sheets = (special(job, options, key, progress, check) if special
                      else self.runner(words, options, key, progress, check))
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
                    activity['summary'] = self._summary(data, options)
                    if options.get('kind') == 'markets':
                        activity['summary']['free'] = self.markets.free(options)
                    self._append_log(activity, 'Поиск завершён.')
                    self._save_activity(conn, job, activity)
                    stamp = now()
                    self.catalog.remember(conn, data.get('Свежие растущие', []), options.get('language', 'ru'), stamp, job)
                    conn.execute("UPDATE niche_jobs SET state='done',progress=100,message='',updated_at=? WHERE id=?",
                                 (stamp, job))
        except Cancelled:
            self._state(job, 'cancelled', 0, 'Поиск отменён.')
        except DomainError as error:    # already written for the user
            self._state(job, 'error', 0, str(error))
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
    def _summary(sheets, options):
        limit = options.get('max_age', NUMBERS['max_age'][0])
        # Counted as the screen does: an old channel that came back to life is a breakout, a merely older one is not.
        fresh = [row for row in sheets.get('Свежие растущие', []) if row.get('Тип') == 'ожил'
                 or row.get('Возраст, дн.') is None or row['Возраст, дн.'] <= limit]
        sources = sorted({row.get('Данные') for row in sheets.get('Все каналы', []) if row.get('Данные')})
        return {'take': [row['Ниша (запрос)'] for row in sheets.get('Ниши', []) if row.get('Вердикт') == 'БРАТЬ'],
                'micro': [row['Микрониша'] for row in sheets.get('Микрониши', [])],
                'fresh': len(fresh), 'by_age': True, 'hits': len(sheets.get('Выстрелившие видео', [])),
                'sources': sources}

    def history(self):
        rows = self.db.all("""SELECT j.*, json_extract(a.activity_json, '$.summary') AS summary
                              FROM niche_jobs j LEFT JOIN niche_job_activity a ON j.id=a.job_id
                              ORDER BY j.created_at DESC, j.rowid DESC LIMIT 100""")
        for row in rows:
            self._decode(row)
            row['summary'] = json.loads(row['summary']) if row['summary'] else None
            if not (row['summary'] or {}).get('by_age') and row['state'] == 'done':
                saved = self.db.one('SELECT sheets_json FROM niche_results WHERE job_id=?', (row['id'],))
                if saved:
                    row['summary'] = self._summary(json.loads(saved['sheets_json']), row['options'])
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
