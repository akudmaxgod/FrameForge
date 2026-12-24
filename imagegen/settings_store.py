"""The settings file: written whole, read forgivingly, keys encrypted for this Windows user."""
import base64
import json
import logging
import os
import time
from functools import lru_cache

from .db import dump

log = logging.getLogger(__name__)
SECRETS = ('deepseek_api_key', 'niche_api_key', 'voicegen_api_key', 'google_api_key', 'google_extra_api_keys')
FROM_ENVIRONMENT = {'deepseek_api_key': 'DEEPSEEK_API_KEY', 'voicegen_api_key': 'VOICEGEN_API_KEY'}
MARK = 'dpapi:'


def _seal(value):
    if not isinstance(value, str) or not value or value.startswith(MARK) or os.name != 'nt':
        return value
    from .stock_secrets import _encrypt_bytes
    try:
        return MARK + base64.b64encode(_encrypt_bytes(value.encode('utf-8'))).decode('ascii')
    except RuntimeError:
        log.warning('Windows could not encrypt a saved key')
        return value


@lru_cache(maxsize=32)
def _open(value):
    """The key itself; empty when it was saved by another Windows user or on another computer."""
    if not value.startswith(MARK):
        return value
    from .stock_secrets import _decrypt_bytes
    try:
        return _decrypt_bytes(base64.b64decode(value[len(MARK):])).decode('utf-8')
    except ValueError:
        return ''


def load(path):
    """Saved values with readable keys, or None when the file is damaged."""
    try:
        saved = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {}
    except ValueError:
        return None
    if not isinstance(saved, dict):
        return None
    return {key: _open(value) if key in SECRETS and isinstance(value, str) else value for key, value in saved.items()}


def save(path, values):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as file:
        file.write(dump({key: _seal(value) if key in SECRETS else value for key, value in values.items()}))
        file.flush()
        os.fsync(file.fileno())  # After a power cut the file is either the old or the new one.
    for attempt in range(5):
        try:
            temporary.replace(path)
            return
        except PermissionError:  # Someone is reading the old file at this very moment.
            if attempt == 4:
                raise
            time.sleep(.05)


def without_environment_copies(values, chosen=()):
    """A key that came from the environment stays there: changing it there must work."""
    return {key: value for key, value in values.items()
            if not (key in FROM_ENVIRONMENT and key not in chosen and value and value == os.environ.get(FROM_ENVIRONMENT[key]))}


def prepare(path):
    """At start: put a damaged file aside, encrypt keys saved as plain text. Returns a message for the user."""
    values = load(path)
    if values is None:
        aside = path.with_name(f'{path.name}.broken-{time.strftime("%Y%m%d-%H%M%S")}')
        path.replace(aside)
        log.error('The settings file is damaged and was put aside as %s', aside.name)
        return (f'Файл настроек был повреждён. Mirage запущен со стандартными настройками: введите ключи и адреса Flow заново. '
                f'Повреждённый файл сохранён рядом: {aside.name}.')
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig')) if values else {}
        kept = without_environment_copies(values)
        if len(kept) != len(values) or os.name == 'nt' and any(
                isinstance(raw.get(key), str) and raw[key] and not raw[key].startswith(MARK) for key in SECRETS):
            # Keys that cannot be opened here are left exactly as they are.
            save(path, {key: raw[key] if key in SECRETS and not value else value for key, value in kept.items()})
    except OSError:
        log.warning('Could not protect the saved keys')
    return ''
