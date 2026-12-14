"""Очистка готового MP4 от C2PA и меток кодировщика (модуль c2pa_clear)."""
import logging
import threading
from uuid import UUID

from . import c2pa_clear
from .db import uid
from .domain import DomainError

_STATUS = {'scan': 'Ищу метки…', 'remux': 'Пересобираю дорожки…',
           'rebuild': 'Чищу контейнер…', 'verify': 'Проверяю результат…'}


class FinishedVideo:
    def __init__(self, root):
        self.directory = root / 'outputs' / 'finished_video'
        self.jobs = {}
        self.lock = threading.Lock()

    def start(self, source, force=False, neutral=False):
        with self.lock:
            if any(job['state'] == 'running' for job in self.jobs.values()):
                raise DomainError('Уже обрабатывается другой ролик.', 409)
            key = uid()
            self.jobs[key] = {'id': key, 'state': 'running', 'progress': 0,
                              'cancel': threading.Event()}
            threading.Thread(target=self._run, args=(key, source, force, neutral),
                             daemon=True).start()
        return self.get(key)

    def cancel(self, key):
        with self.lock:
            if key in self.jobs:
                self.jobs[key]['cancel'].set()
        return self.get(key)

    def get(self, key):
        with self.lock:
            if key in self.jobs:
                return {name: value for name, value in self.jobs[key].items() if name != 'cancel'}
        try:
            valid = str(UUID(key)) == key
        except ValueError:
            valid = False
        if valid and (self.directory / (key + '.mp4')).is_file():
            return {'id': key, 'state': 'ready', 'progress': 100,
                    'url': f'/api/finished-video/{key}/download'}
        raise DomainError('Обработка не найдена.', 404)

    def path(self, key):
        if self.get(key)['state'] != 'ready':
            raise DomainError('Ролик ещё не готов.', 409)
        return self.directory / (key + '.mp4')

    def _run(self, key, source, force, neutral):
        output = self.directory / (key + '.mp4')
        job = self.jobs[key]

        def progress(fraction, eta):
            with self.lock:
                job['progress'] = min(99, round(100 * fraction))
                job['eta'] = None if eta is None else round(eta)

        def status(value):
            with self.lock:
                job['backend'] = _STATUS.get(value, value)

        try:
            result = c2pa_clear.clean_file(
                str(source), str(output), progress=progress, status=status,
                should_cancel=job['cancel'].is_set, force=force, neutral_handlers=neutral)
            with self.lock:
                if result.skipped:
                    job.update(state='skipped', progress=100,
                               scan_before=result.scan_before,
                               note='В файле нет следов C2PA и кодировщика, обработка не нужна.')
                else:
                    job.update(state='ready', progress=100, url=f'/api/finished-video/{key}/download',
                               size=result.size, verify_ok=result.verify_ok, notes=list(result.notes),
                               scan_before=result.scan_before, scan_after=result.scan_after)
        except c2pa_clear.CancelledError:
            with self.lock:
                job.update(state='cancelled')
        except Exception as error:
            logging.getLogger(__name__).exception('Finished video cleaning failed')
            message = str(error) if isinstance(error, (DomainError, c2pa_clear.CleanError)) else \
                'Не удалось обработать MP4. Проверьте, что файл воспроизводится и ffmpeg установлен.'
            with self.lock:
                job.update(state='failed', error=message)
        finally:
            source.unlink(missing_ok=True)
