"""Durable VoiceGen jobs and project voice-track selection."""
import hashlib
import json
import logging
import math
from pathlib import Path
import tempfile
import threading
from time import sleep

from .db import dump, now, uid
from .domain import DomainError
from .editing import probe
from .voice_source import narration_text
from .voicegen import VoiceGenClient, VoiceGenError

ACTIVE = ('queued', 'running', 'downloading')
TERMINAL = ('done', 'error', 'cancelled')
MAX_TEXT = 1_000_000


def _unwrap(response):
    return response.get('task', response) if isinstance(response, dict) else {}


def _task_id(task):
    return task.get('id') or task.get('task_id') or task.get('remote_task_id')


def _options(text, options):
    def string(key, fallback='', limit=180):
        value = options.get(key, fallback)
        if not isinstance(value, str) or len(value) > limit:
            raise DomainError('Некорректное поле VoiceGen: ' + key)
        return value.strip()

    def number(key, low, high, default=None, integer=False):
        value = options.get(key, default)
        if value is None:
            return None
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high or (integer and type(value) is not int):
            raise DomainError(f'Параметр {key} должен быть от {low} до {high}.')
        return value

    voice_id = string('voice_id')
    source = string('voice_source', 'auto')
    if not voice_id or source not in ('auto', 'elevenlabs', 'cartesia', 'clone'):
        raise DomainError('Выберите голос VoiceGen.')
    payload = {'text': text, 'voice_id': voice_id, 'voice_source': source, 'voice_engine': 'cartesia',
               'filename': 'voice.mp3', 'include_timestamps': True, 'timestamps_granularity': 'phrase',
               'result_format': 'single'}
    preset = string('settings_preset')
    if preset:
        if preset not in ('standard', 'stable', 'expressive', 'fast'):
            raise DomainError('Неизвестный пресет VoiceGen.')
        payload['settings_preset'] = preset
    else:
        payload['voice_engine_settings'] = {'speed': number('speed', 60, 150, 100),
                                             'volume': number('volume', 50, 200, 100)}
    for key in ('model_id', 'template_id'):
        value = string(key)
        if value:
            payload[key] = value
    for key, low, high in (('chunk_size', 250, 5000), ('thread_count', 1, 50)):
        value = number(key, low, high, integer=True)
        if value is not None:
            payload[key] = value
    return payload, string('voice_name') or voice_id


class VoiceGeneration:
    def __init__(self, service, client_factory=VoiceGenClient, wait=sleep):
        self.service = service
        self.db = service.db
        self.client_factory = client_factory
        self.wait = wait
        self.lock = threading.Lock()
        self.workers = set()

    def _key(self):
        return self.service.settings().get('voicegen_api_key', '').strip()

    def client(self):
        key = self._key()
        if not key:
            raise VoiceGenError('Добавьте ключ VoiceGen в настройках Mirage.', 401)
        return self.client_factory(key)

    def account(self):
        if not self._key():
            return {'configured': False}
        raw = self.client().me()
        data = raw.get('profile', raw.get('me', raw))
        package = data.get('character_package')
        if isinstance(package, dict):
            # The field names of the paid balance are not documented: keep every plain number,
            # flag and date of the package (no tokens or nested objects).
            package = {key: value for key, value in package.items()
                       if isinstance(value, (int, float, bool)) or (isinstance(value, str) and len(value) <= 64
                       and any(word in key for word in ('name', 'title', 'expires', 'until', 'date', 'plan')))}
        plain = {key: value for key, value in data.items()
                 if isinstance(value, (int, float, bool)) and ('char' in key or 'remaining' in key or 'limit' in key)}
        return {**plain, **{key: data[key] for key in ('free_generation_remaining_chars', 'max_threads',
                   'has_active_subscription', 'package_expires_at', 'character_package_expires_at',
                   'remaining_chars', 'paid_remaining_chars') if key in data},
                'configured': True, 'character_package': package}

    def preview(self, voice_id, source):
        client = self.client()
        digest = hashlib.sha256(dump([self._key(), source, voice_id]).encode()).hexdigest()
        directory = self.service.root / 'cache' / 'voicegen_previews'
        path = directory / (digest + '.audio')
        if path.is_file():
            return path.read_bytes()
        directory.mkdir(parents=True, exist_ok=True)
        audio = client.preview(voice_id, source)
        self._write_atomic(path, audio)
        return audio

    def clone(self, data):
        """Send a 3-60 s sample to VoiceGen; the clone job is polled by clone_status."""
        import base64, binascii
        filename = data.get('filename')
        name = data.get('voice_name') or ''
        if not isinstance(filename, str) or not filename.lower().endswith(('.mp3', '.wav')):
            raise DomainError('Для клона нужна запись MP3 или WAV.')
        if not isinstance(name, str) or len(name) > 100:
            raise DomainError('Название голоса — до 100 символов.')
        try:
            audio = base64.b64decode(data.get('audio_b64') or '', validate=True)
        except (binascii.Error, TypeError, ValueError):
            raise DomainError('Файл записи повреждён.') from None
        if not 0 < len(audio) <= 15_000_000:
            raise DomainError('Запись для клона должна быть не больше 15 МБ.')
        client = self.client()
        with tempfile.TemporaryDirectory(dir=self.service.root) as directory:
            sample = Path(directory) / ('sample' + Path(filename).suffix.lower())
            sample.write_bytes(audio)
            duration = probe(sample, 'audio')
        if not 3000 <= duration <= 60000:
            raise DomainError('Запись для клона должна длиться от 3 до 60 секунд.')
        return self._clone_public(client.clone(audio, filename, name.strip()))

    def clone_status(self, job_id):
        return self._clone_public(self.client().clone_job(job_id))

    @staticmethod
    def _clone_public(raw):
        job = raw.get('job', raw) if isinstance(raw, dict) else {}
        result = job.get('result') if isinstance(job.get('result'), dict) else {}
        voice = job.get('voice') if isinstance(job.get('voice'), dict) else {}
        status = job.get('status') or job.get('state') or 'queued'
        return {'id': str(job.get('id') or job.get('job_id') or ''), 'status': status,
                'voice_id': job.get('voice_id') or result.get('voice_id') or voice.get('voice_id') or voice.get('id'),
                'voice_name': job.get('voice_name') or result.get('voice_name') or voice.get('name'),
                'error': job.get('error_message') or job.get('error')}

    def start(self, project_id, text, options):
        self.service.project(project_id)
        self.client()
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise DomainError('Введите текст от 1 до 1 000 000 символов.')
        payload, name = _options(text, options)
        stamp = now()
        retry = None
        with self.db.transaction() as conn:
            existing = conn.execute("SELECT * FROM voice_jobs WHERE project_id=? AND state IN ('queued','running','downloading')",
                                    (project_id,)).fetchone()
            if existing:
                previous = json.loads(existing['settings_json'])
                previous.pop('client_task_id', None)
                if previous != payload or existing['cancel_requested']:
                    raise DomainError('Дождитесь завершения текущей озвучки.', 409)
                job_id = existing['id']
            else:
                # A timed-out create or download can be retried from the same form.
                # Reuse that exact request instead of risking a second debit.
                for candidate in conn.execute("SELECT id,settings_json FROM voice_jobs WHERE project_id=? AND state='error' AND retryable=1 ORDER BY updated_at DESC", (project_id,)):
                    previous = json.loads(candidate['settings_json'])
                    previous.pop('client_task_id', None)
                    if previous == payload:
                        retry = candidate['id']
                        break
                if retry:
                    job_id = retry
                    conn.execute("UPDATE voice_jobs SET state='running',error=NULL,retryable=0,updated_at=? WHERE id=?",
                                 (stamp, job_id))
            if not existing and not retry:
                job_id = uid()
                payload['client_task_id'] = uid()
                conn.execute('''INSERT INTO voice_jobs(id,project_id,client_task_id,state,text_chars,voice_id,voice_name,
                             model_id,settings_json,created_at,updated_at) VALUES(?,?,?,'queued',?,?,?,?,?,?,?)''',
                             (job_id, project_id, payload['client_task_id'], len(text), payload['voice_id'], name,
                              payload.get('model_id'), dump(payload), stamp, stamp))
        self._launch(job_id)
        return self.job(project_id, job_id)

    def resume(self):
        for row in self.db.all("SELECT id FROM voice_jobs WHERE state IN ('queued','running','downloading')"):
            self._launch(row['id'])

    def _launch(self, job_id):
        with self.lock:
            if job_id not in self.workers:
                self.workers.add(job_id)
                threading.Thread(target=self._run, args=(job_id,), daemon=True).start()

    def _get(self, job_id, project_id=None):
        job = self.db.one('SELECT * FROM voice_jobs WHERE id=?', (job_id,))
        if not job or (project_id is not None and job['project_id'] != project_id):
            raise DomainError('Задача озвучки не найдена.', 404)
        return dict(job)

    @staticmethod
    def _public(job):
        return {key: job[key] for key in ('id', 'project_id', 'state', 'text_chars', 'voice_id', 'voice_name',
                'model_id', 'asset_id', 'duration_ms', 'error', 'progress', 'cancel_requested', 'created_at', 'updated_at')}

    def job(self, project_id, job_id):
        return self._public(self._get(job_id, project_id))

    def cancel(self, project_id, job_id):
        self._get(job_id, project_id)
        with self.db.transaction() as conn:
            conn.execute("""UPDATE voice_jobs SET cancel_requested=1,updated_at=?
                WHERE id=? AND state IN ('queued','running','downloading')""", (now(), job_id))
        self._launch(job_id)
        return self.job(project_id, job_id)

    def _update(self, job_id, state, progress=0, error=None, remote=None, retryable=False):
        with self.db.transaction() as conn:
            conn.execute('''UPDATE voice_jobs SET state=?,progress=?,error=?,remote_task_id=COALESCE(?,remote_task_id),
                         updated_at=?,retryable=? WHERE id=? AND state NOT IN ('done','cancelled')''', (state, progress, error, remote, now(), retryable, job_id))

    def _retry(self, call):
        for attempt in range(3):
            try:
                return call()
            except VoiceGenError as error:
                if attempt == 2 or not error.retryable:
                    raise
                self.wait(3)

    def _run(self, job_id):
        try:
            job = self._get(job_id)
            if job['state'] in TERMINAL:
                return
            if job['state'] == 'queued':
                with self.db.transaction() as conn:
                    fresh = conn.execute('SELECT cancel_requested FROM voice_jobs WHERE id=?', (job_id,)).fetchone()
                    if not fresh:
                        return
                    next_state = 'cancelled' if fresh['cancel_requested'] else 'running'
                    conn.execute('UPDATE voice_jobs SET state=?,updated_at=? WHERE id=?', (next_state, now(), job_id))
                if next_state == 'cancelled':
                    return
            client = self.client()
            remote = job['remote_task_id']
            if not remote:
                payload = json.loads(job['settings_json'])
                task = _unwrap(self._retry(lambda: client.create_task(payload)))
                remote = _task_id(task)
                if not isinstance(remote, (str, int)) or not remote:
                    raise VoiceGenError('VoiceGen не вернул номер задачи.', retryable=True)
                remote = str(remote)
                self._update(job_id, 'running', remote=remote)
            cancel_sent = False
            while True:
                pending_cancel = self._get(job_id)['cancel_requested']
                task = _unwrap(self._retry(lambda: client.task(remote)))
                status = task.get('status') or task.get('state')
                if status == 'cancelled':
                    self._update(job_id, 'cancelled')
                    return
                if status == 'error':
                    self._update(job_id, 'error', error=client.safe_text(task.get('error_message'), 'Не удалось создать озвучку.'))
                    return
                if status == 'done':
                    self._update(job_id, 'downloading', 100)
                    self._finish(job, remote, task, client)
                    return
                if status not in ('queued', 'running'):
                    raise VoiceGenError('VoiceGen вернул неизвестное состояние задачи.')
                if pending_cancel and not cancel_sent:
                    try:
                        self._retry(lambda: client.cancel(remote))
                    except VoiceGenError as error:
                        if error.status != 409:
                            raise
                    cancel_sent = True
                progress = max(0, min(100, int(task.get('progress') or 0)))
                self._update(job_id, 'running', progress)
                self.wait(3)
        except DomainError as error:
            self._update(job_id, 'error', error=str(error), retryable=getattr(error, 'retryable', False))
        except Exception:
            # Provider payloads and credentials must never appear in a traceback or a response.
            logging.getLogger(__name__).warning('VoiceGen job failed (%s)', job_id)
            self._update(job_id, 'error', error='Не удалось сохранить озвучку. Проверьте доступность проекта.')
        finally:
            with self.lock:
                self.workers.discard(job_id)
            # A retry may have been submitted just after this worker set a terminal state.
            current = self.db.one('SELECT state FROM voice_jobs WHERE id=?', (job_id,))
            if current and current['state'] in ACTIVE:
                self._launch(job_id)

    @staticmethod
    def _write_atomic(destination, data):
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(data)
                file.close()
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)

    def _finish(self, job, remote, task, client):
        for attempt in range(5):
            timestamps = task.get('timestamps_url')
            if timestamps and task.get('timestamps_complete') is not False:
                break
            if attempt == 4:
                raise VoiceGenError('VoiceGen завершил озвучку, но субтитры ещё недоступны.', retryable=True)
            self.wait(3)
            task = _unwrap(self._retry(lambda: client.task(remote)))
        downloaded = self._retry(lambda: client.download(remote))
        srt = self._retry(lambda: client.download_url(timestamps))
        if not srt:
            raise VoiceGenError('VoiceGen вернул пустой файл субтитров.')
        with tempfile.TemporaryDirectory(dir=self.service.root) as directory:
            source = Path(directory) / 'voice.mp3'
            source.write_bytes(downloaded)

            def finish(conn, asset_id, duration, target):
                subtitle = target.with_suffix('.srt')
                saved = conn.execute("""UPDATE voice_jobs SET state='done',progress=100,asset_id=?,srt_path=?,
                             duration_ms=?,updated_at=?,error=NULL WHERE id=? AND state='downloading' AND asset_id IS NULL""",
                             (asset_id, str(subtitle.relative_to(self.service.root)), duration, now(), job['id']))
                if not saved.rowcount:
                    raise DomainError('Задача уже обработана.', 409)
                self._write_atomic(subtitle, srt)

            self.service.editing.import_audio_file(job['project_id'], source, 'voice.mp3', on_import=finish)

    def detail(self, project_id):
        project = self.service.project(project_id)
        tracks = []
        for row in self.db.all('''SELECT a.id,a.path,g.created_at,g.snapshot,j.voice_name,j.duration_ms,j.srt_path
                                  FROM assets a JOIN generations g ON g.id=a.generation_id
                                  LEFT JOIN voice_jobs j ON j.asset_id=a.id
                                  WHERE a.project_id=? AND g.purpose='edit_audio' ORDER BY g.created_at DESC''', (project_id,)):
            item = dict(row)
            metadata = json.loads(item.pop('snapshot'))
            path = self.service.root / item.pop('path')
            duration = item['duration_ms'] or metadata.get('duration_ms')
            if not duration:
                try:
                    duration = probe(path, 'audio')
                except (DomainError, OSError):
                    continue
            item.update(duration_ms=duration, name=item['voice_name'] or metadata.get('filename') or 'Аудиофайл' + path.suffix,
                        has_srt=bool(item.pop('srt_path')), format=path.suffix.lstrip('.'))
            tracks.append(item)
        selection = self.db.one('SELECT asset_id FROM voice_selection WHERE project_id=?', (project_id,))
        jobs = self.db.all('SELECT * FROM voice_jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 20', (project_id,))
        return {'text': narration_text(project.get('story') or ''), 'tracks': tracks,
                'selected_asset_id': selection['asset_id'] if selection else None,
                'jobs': [self._public(job) for job in jobs]}

    def select(self, project_id, asset_id):
        with self.db.transaction() as conn:
            found = conn.execute('''SELECT a.id FROM assets a JOIN generations g ON g.id=a.generation_id
                                    WHERE a.project_id=? AND a.id=? AND g.purpose='edit_audio' ''',
                                 (project_id, asset_id)).fetchone()
            if not found:
                raise DomainError('Дорожка этого проекта не найдена.', 404)
            conn.execute('''INSERT INTO voice_selection(project_id,asset_id) VALUES(?,?)
                         ON CONFLICT(project_id) DO UPDATE SET asset_id=excluded.asset_id''', (project_id, asset_id))
        return {'asset_id': asset_id}

    def subtitles(self, project_id, asset_id):
        row = self.db.one('SELECT srt_path FROM voice_jobs WHERE project_id=? AND asset_id=? AND state=?',
                          (project_id, asset_id, 'done'))
        if not row or not row['srt_path']:
            raise DomainError('Субтитры не найдены.', 404)
        try:
            return (self.service.root / row['srt_path']).read_bytes()
        except FileNotFoundError:
            raise DomainError('Субтитры не найдены.', 404) from None
