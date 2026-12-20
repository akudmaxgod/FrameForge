"""HTTP client for the VoiceGen single-voice API."""
import json
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .domain import DomainError

BASE_URL = 'https://api.qw1voicegencore.pro'
PREFIX = '/api/v1/client'
CATALOGS = {'elevenlabs': 'elevenlabs/voices', 'cartesia': 'cartesia/voices',
            'custom': 'custom-voices', 'favorite': 'favorite-voices'}


class VoiceGenError(DomainError):
    def __init__(self, message, status=503, *, retryable=False):
        super().__init__(message, status)
        self.retryable = retryable


def _origin(url):
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != 'https' and _origin(req.full_url) != _origin(newurl):
            raise VoiceGenError('VoiceGen вернул небезопасную ссылку.')
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected and _origin(req.full_url) != _origin(newurl):
            redirected.remove_header('Authorization')
        return redirected


class VoiceGenClient:
    def __init__(self, api_key, base_url=BASE_URL, opener=None):
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip('/')
        self.opener = opener if opener is not None else build_opener(_SafeRedirect())

    def safe_text(self, value, fallback):
        if not isinstance(value, str) or not value.strip():
            return fallback
        return (value.replace(self.api_key, '[скрыто]') if self.api_key else value)[:800]

    def _request(self, path, method='GET', payload=None, binary=False, raw=None, content_type=None):
        url = urljoin(self.base_url + '/', path)
        try:
            parsed = urlsplit(url)
            same = _origin(url) == _origin(self.base_url)
            if parsed.username or parsed.password or not parsed.hostname or (not same and parsed.scheme != 'https'):
                raise ValueError()
        except ValueError:
            raise VoiceGenError('VoiceGen вернул недействительную ссылку.') from None
        headers = {'Accept': '*/*' if binary else 'application/json'}
        if same:
            headers['Authorization'] = 'Bearer ' + self.api_key
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        if raw is not None:
            headers['Content-Type'], body = content_type, raw
        try:
            request = Request(url, data=body, headers=headers, method=method)
            with self.opener.open(request, timeout=300 if binary else 30) as response:
                data = response.read()
            return data if binary else json.loads(data)
        except HTTPError as error:
            code = error.code
            if code in (404, 409, 422):
                with error:
                    try:
                        info = json.loads(error.read(16384))
                        detail = info.get('detail') or info.get('error_message')
                    except (OSError, ValueError, AttributeError):
                        detail = None
                raise VoiceGenError(self.safe_text(detail, f'VoiceGen отклонил запрос (HTTP {code}).'), code) from None
            error.close()
            messages = {401: 'Неверный ключ VoiceGen', 403: 'Нет активного пакета VoiceGen',
                        429: 'Слишком много запросов к VoiceGen',
                        502: 'VoiceGen временно недоступен', 503: 'VoiceGen временно недоступен'}
            raise VoiceGenError(messages.get(code, f'Ошибка VoiceGen (HTTP {code}).'), code,
                                retryable=code == 429 or code >= 500) from None
        except (OSError, URLError):
            raise VoiceGenError('Связь с VoiceGen прервалась.', retryable=True) from None
        except (TypeError, ValueError):
            raise VoiceGenError('VoiceGen вернул некорректный ответ.',
                                retryable=method == 'POST' and path == PREFIX + '/tasks') from None

    def me(self):
        return self._request(PREFIX + '/me')

    def models(self):
        return self._request(PREFIX + '/models')

    def presets(self):
        return self._request(PREFIX + '/generation-presets')

    def templates(self):
        return self._request(PREFIX + '/templates')

    def voices(self, source, query='', category='all', page=1, page_size=30):
        if source not in CATALOGS:
            raise VoiceGenError('Неизвестный каталог голосов.', 400)
        path = PREFIX + '/' + CATALOGS[source]
        if source in ('elevenlabs', 'cartesia'):
            params = {'query': query, 'page': page, 'page_size': page_size}
            if source == 'cartesia':
                params['category'] = category
            return self._request(path + '?' + urlencode(params))
        result = self._request(path)
        voices = result if isinstance(result, list) else result.get('voices', result.get('items', []))
        query = query.casefold()
        voices = [v for v in voices if query in str(v.get('name', '')).casefold()
                  or query in str(v.get('voice_id', '')).casefold()]
        start = (page - 1) * page_size
        return {'voices': voices[start:start+page_size], 'page': page,
                'total_pages': (len(voices) + page_size - 1) // page_size}

    def preview(self, voice_id, source):
        if source not in ('elevenlabs', 'cartesia', 'custom'):
            raise VoiceGenError('Неизвестный источник голоса.', 400)
        return self._request(f'{PREFIX}/{CATALOGS[source]}/{quote(voice_id, safe="")}/preview', binary=True)

    def set_favorite(self, voice_id, value):
        return self._request(f'{PREFIX}/voices/{quote(voice_id, safe="")}/favorite', 'PUT', {'is_favorite': value})

    def create_task(self, payload):
        return self._request(PREFIX + '/tasks', 'POST', payload)

    def task(self, task_id):
        return self._request(self._task_path(task_id))

    def cancel(self, task_id):
        return self._request(self._task_path(task_id) + '/cancel', 'POST', {})

    def download(self, task_id):
        return self._request(self._task_path(task_id) + '/download', binary=True)

    def download_url(self, url):
        return self._request(url, binary=True)

    def _task_path(self, task_id):
        return f'{PREFIX}/tasks/{quote(task_id, safe="")}'

    def clone(self, audio, filename, voice_name=''):
        """Start an async clone: POST multipart audio_file (+ voice_name)."""
        boundary = 'mirage' + uuid.uuid4().hex
        safe = ''.join(ch for ch in filename if ch.isalnum() or ch in '._-')[:80] or 'voice.mp3'
        mime = 'audio/wav' if safe.lower().endswith('.wav') else 'audio/mpeg'
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="audio_file"; filename="{safe}"\r\n'
                 f'Content-Type: {mime}\r\n\r\n'.encode(), audio, b'\r\n']
        if voice_name:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="voice_name"\r\n\r\n'.encode()
                         + voice_name.encode() + b'\r\n')
        parts.append(f'--{boundary}--\r\n'.encode())
        return self._request(PREFIX + '/voice-jobs/clone', 'POST', raw=b''.join(parts),
                             content_type='multipart/form-data; boundary=' + boundary)

    def clone_job(self, job_id):
        return self._request(f'{PREFIX}/voice-jobs/{quote(str(job_id), safe="")}')
