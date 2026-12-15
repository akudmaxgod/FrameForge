"""Associate the local application with an explicitly opened Flow tool."""
import re

from .domain import DomainError

TOOL_PATH = re.compile(r'/project/([A-Za-z0-9_-]{1,100})/tool/[A-Za-z0-9_-]{1,100}/?')


def discover(app, data):
    path = data.get('path')
    if not isinstance(path, str) or not TOOL_PATH.fullmatch(path):
        raise DomainError('Некорректный адрес инструмента Google Flow.', 400)
    url = 'https://flow.google.com' + path.rstrip('/')
    settings = app.service.settings()
    primary = settings.get('flow_project_url')
    if not primary:
        app.service.save_settings({'flow_project_url': url})
        app.flow_link_auto = url
        app.flow_link_candidate = None
    elif url not in (primary, settings.get('flow_backup_project_url')):
        app.flow_link_candidate = url


def flow_link_state(app):
    settings = app.service.settings()
    primary = settings.get('flow_project_url') or ''
    backup = settings.get('flow_backup_project_url') or ''
    candidate = app.flow_link_candidate
    return {'primary': primary, 'backup': backup,
            'automatic': bool(primary and primary == app.flow_link_auto),
            'candidate': candidate if candidate not in (primary, backup) else None}


def select_link(app, data):
    state = flow_link_state(app)
    candidate = state['candidate']
    role = data.get('role')
    if not candidate or data.get('url') != candidate or role not in ('primary','backup'):
        raise DomainError('Предложение о привязке устарело. Откройте инструмент снова.', 409)
    key = 'flow_project_url' if role == 'primary' else 'flow_backup_project_url'
    app.service.save_settings({key: candidate})
    app.flow_link_candidate = None
    return flow_link_state(app)
