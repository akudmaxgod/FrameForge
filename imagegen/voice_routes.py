"""Local VoiceGen API and its media responses."""
from dataclasses import dataclass
import re
from urllib.parse import unquote

from .domain import DomainError

PROJECT = re.compile(r'^/api/projects/([^/]+)/voice(?:/(.*))?$')
VOICE = re.compile(r'^/api/voicegen/voices/([^/]+)/(preview|favorite)$')


@dataclass
class VoiceMedia:
    data: bytes
    mime: str
    headers: dict | None = None


def is_voice_route(path):
    return path.startswith('/api/voicegen/') or bool(PROJECT.fullmatch(path))


def _fields(value, keys):
    return {key: value[key] for key in keys if key in value}


def dispatch_voice(service, method, path, data, query):
    def param(name, default):
        return query.get(name, [default])[0]

    if path == '/api/voicegen/account' and method == 'GET':
        return service.account()
    if path == '/api/voicegen/models' and method == 'GET':
        raw = service.client().models()
        return {'default_model_id': raw.get('default_model_id'),
                'models': [_fields(item, ('id', 'name', 'preview', 'snapshot', 'available_until'))
                           for item in raw.get('models', [])]}
    if method == 'GET' and path in ('/api/voicegen/presets', '/api/voicegen/templates'):
        presets = path.endswith('presets')
        client = service.client()
        key = 'presets' if presets else 'templates'
        raw = client.presets() if presets else client.templates()
        items = raw if isinstance(raw, list) else raw.get(key, raw.get('items', []))
        if isinstance(items, dict):
            items = [dict(value, id=name) if isinstance(value, dict) else {'id': name, 'name': value}
                     for name, value in items.items()]
        return {key: [_fields(item, ('id', 'name', 'title', 'label', 'description', 'model_id'))
                      for item in items if isinstance(item, dict) and item.get('id')]}
    if path == '/api/voicegen/voices' and method == 'GET':
        source, category = param('source', 'elevenlabs'), param('category', 'all')
        try:
            page = int(param('page', '1'))
            size = int(param('page_size', '30'))
        except ValueError:
            raise DomainError('Некорректная страница каталога.') from None
        if not 1 <= page <= 10000 or not 1 <= size <= 100 or category not in ('all', 'official', 'shared'):
            raise DomainError('Некорректные параметры каталога.')
        raw = service.client().voices(source, param('query', '')[:180], category, page, size)
        voices = [_fields(item, ('id', 'voice_id', 'elevenlabs_voice_id', 'provider', 'voice_source',
                                'category', 'name', 'language', 'gender', 'is_favorite'))
                  for item in raw.get('voices', []) if isinstance(item, dict)]
        return {'voices': voices, 'page': raw.get('page', page), 'total_pages': raw.get('total_pages', page)}
    if path == '/api/voicegen/clone' and method == 'POST':
        return service.clone(data)
    clone = re.fullmatch(r'/api/voicegen/clone/([^/]+)', path)
    if clone and method == 'GET':
        return service.clone_status(unquote(clone.group(1)))
    match = VOICE.fullmatch(path)
    if match:
        voice_id, action = match.groups()
        if method == 'GET' and action == 'preview':
            audio = service.preview(unquote(voice_id), param('source', 'elevenlabs'))
            mime = 'audio/wav' if audio.startswith(b'RIFF') else 'audio/mpeg'
            return VoiceMedia(audio, mime)
        if method == 'PUT' and action == 'favorite':
            value = data.get('is_favorite')
            if type(value) is not bool:
                raise DomainError('Укажите, нужно ли добавить голос в избранное.')
            service.client().set_favorite(unquote(voice_id), value)
            return {'is_favorite': value}
    match = PROJECT.fullmatch(path)
    if match:
        project, tail = match.groups()
        if method == 'GET' and not tail:
            return service.detail(project)
        if method == 'POST' and tail == 'jobs':
            return service.start(project, data.get('text'), data)
        if method == 'POST' and tail == 'select':
            return service.select(project, data.get('asset_id'))
        parts = (tail or '').split('/')
        if len(parts) == 2 and method == 'GET':
            if parts[0] == 'jobs':
                return service.job(project, parts[1])
            if parts[1] == 'srt':
                return VoiceMedia(service.subtitles(project, parts[0]), 'application/x-subrip',
                                  {'Content-Disposition': 'attachment; filename="voice.srt"'})
        if len(parts) == 3 and parts[0] == 'jobs' and parts[2] == 'cancel' and method == 'POST':
            return service.cancel(project, parts[1])
    raise DomainError('Не найдено.', 404)
