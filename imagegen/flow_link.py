"""Associate the local application with an explicitly opened Flow tool."""
import re

from .domain import DomainError
from .flow_accounts import MAX_ACCOUNTS, link_account, links, project_of

TOOL_PATH = re.compile(r'(?:/u/[0-9]{1,2})?/project/([A-Za-z0-9_-]{1,100})/tool/[A-Za-z0-9_-]{1,100}/?')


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
    elif project_of(url) in {project_of(link) for _, link in links(settings)}:
        follow_account_number(app, settings, url, newer_tool=data.get('video_pool') is True)
    else:
        app.flow_link_candidate = url
        # Several accounts are usually set up in a row: keep every tool that reported.
        others = [link for link in getattr(app, 'flow_link_found', []) if project_of(link) != project_of(url)]
        app.flow_link_found = [*others, url][-MAX_ACCOUNTS:]


def follow_account_number(app, settings, url, newer_tool=False):
    """Google renumbers the accounts of a browser (/u/1, /u/2) when they change.

    A saved address with the old number would open somebody else's account, so it
    follows the number under which the same Flow project is open right now.
    A newer MirageBridge added to that project replaces the address of the old one.
    """
    def renumber(link):
        if newer_tool and project_of(link) == project_of(url) and link.split('?')[0].rstrip('/') != url:
            return url
        if project_of(link) != project_of(url) or link_account(link) == link_account(url):
            return link
        prefix = re.match(r'https://flow\.google\.com/(?:u/\d{1,2}/)?', url).group(0)
        return re.sub(r'^https://flow\.google\.com/(?:u/\d{1,2}/)?', lambda _: prefix, link.strip())

    changed = {key: renumber(settings[key]) for key in ('flow_project_url', 'flow_backup_project_url') if settings.get(key)}
    if settings.get('flow_extra_project_urls'):
        changed['flow_extra_project_urls'] = [renumber(link) for link in settings['flow_extra_project_urls']]
    changed = {key: value for key, value in changed.items() if value != settings[key]}
    if changed:
        try:
            app.service.save_settings(changed)
        except DomainError:
            pass  # Settings are locked during a generation; the next opened tab repeats this.


def flow_link_state(app):
    settings = app.service.settings()
    primary = settings.get('flow_project_url') or ''
    backup = settings.get('flow_backup_project_url') or ''
    candidate = app.flow_link_candidate
    extra = [url for url in settings.get('flow_extra_project_urls') or [] if url]
    known = {project_of(url) for _, url in links(settings)}
    found = [url for url in getattr(app, 'flow_link_found', []) if project_of(url) not in known]
    return {'primary': primary, 'backup': backup, 'extra': extra, 'found': found, 'full': len(links(settings)) >= MAX_ACCOUNTS,
            'automatic': bool(primary and primary == app.flow_link_auto),
            'candidate': candidate if candidate not in (primary, backup, *extra) else None}


def select_link(app, data):
    state = flow_link_state(app)
    candidate = data.get('url')
    role = data.get('role')
    if not candidate or candidate not in (state['candidate'], *state['found']) or role not in ('primary', 'backup', 'add', 'renew'):
        raise DomainError('Предложение о привязке устарело. Откройте инструмент снова.', 409)
    if role == 'renew':  # A new copy of the tool in a Google account that is already listed.
        old = next((name for name, link in links(app.service.settings()) if link and link_account(link) == link_account(candidate)), None)
        if old in ('primary', 'backup'):
            role = old
        elif old:
            app.service.save_settings({'flow_extra_project_urls': [
                candidate if link_account(link) == link_account(candidate) else link for link in state['extra']]})
            return flow_link_state(app)
        else:
            role = 'add'
    if role == 'add':  # The first free place in the list.
        role = 'primary' if not state['primary'] else 'backup' if not state['backup'] else 'extra'
    if role == 'extra':
        app.service.save_settings({'flow_extra_project_urls': [*state['extra'], candidate]})
    else:
        app.service.save_settings({'flow_project_url' if role == 'primary' else 'flow_backup_project_url': candidate})
    if app.flow_link_candidate == candidate:
        app.flow_link_candidate = None
    return flow_link_state(app)
