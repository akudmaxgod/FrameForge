"""The user's Flow accounts, and handing an unfinished queue to another one.

Every open Flow tab reports to the server, but only one owns the queue.  When
the owner runs into a usage limit, or Flow stops delivering pictures there, the
owner asks for a handover and the tab of the other configured account gets the
lease together with an ordinary start command: it makes the missing frames.

A Google check for suspicious activity is deliberately not a reason to switch:
that pause is for the user to resolve.
"""
import re
import secrets

from .domain import DomainError, MAX_SCENES

TAB_TTL = 100  # A hidden browser tab may report only once a minute.
ACK_SECONDS = 150
# Clips are paid with credits that return much later than the picture limit.
COOLDOWN_SECONDS = {'limit': 3600, 'silent': 900, 'video': 6 * 3600}
MAX_ACCOUNTS = 8
ROLES = ('primary', 'backup', *(f'account{number}' for number in range(3, MAX_ACCOUNTS + 1)))
NAMES = {'primary': 'основной аккаунт', 'backup': 'резервный аккаунт',
         **{f'account{number}': f'аккаунт {number}' for number in range(3, MAX_ACCOUNTS + 1)}}
SAME_ACCOUNT = 'Вкладки Flow открыты в одном аккаунте Google, лимит у них общий.'
_PROJECT = re.compile(r'https://flow\.google\.com/(?:u/\d{1,2}/)?project/([A-Za-z0-9_-]{1,100})(?:[/?#]|$)')


def project_of(url):
    match = _PROJECT.match(url.strip()) if isinstance(url, str) else None
    return match.group(1) if match else None


def link_account(url):
    """Number of the Google account inside a Flow address (0 is the first one)."""
    if not project_of(url):
        return None
    match = re.match(r'https://flow\.google\.com/u/(\d{1,2})/', url.strip())
    return int(match.group(1)) if match else 0


def links(settings):
    """Configured accounts in the user's order: ``(role, address)``.

    The main one is always present, even without a saved address: any Flow
    project that is not on the list works as the main account.
    """
    main = settings.get('flow_project_url') or ''
    extra = settings.get('flow_extra_project_urls')
    result, seen = [('primary', main)], {project_of(main)}
    for role, url in zip(ROLES[1:], [settings.get('flow_backup_project_url'), *(extra if isinstance(extra, list) else [])]):
        flow = project_of(url)
        if flow and flow not in seen:
            result.append((role, url))
            seen.add(flow)
    return result


def check_extra(settings):
    """Clean list of the accounts after the second one, or an error for the user."""
    extra = settings.get('flow_extra_project_urls')
    if not isinstance(extra, list) or len(extra) > MAX_ACCOUNTS - 2 or not all(isinstance(url, str) and len(url) <= 2000 for url in extra):
        raise DomainError(f'Аккаунтов Flow может быть не больше {MAX_ACCOUNTS}.')
    extra = [url.strip() for url in extra if url.strip()]
    seen = {project_of(settings.get('flow_project_url')), project_of(settings.get('flow_backup_project_url'))} - {None}
    for number, url in enumerate(extra, 3):
        flow = project_of(url)
        if not flow:
            raise DomainError(f'Аккаунт {number}: нужна ссылка на инструмент внутри проекта Flow.')
        if flow in seen:
            raise DomainError(f'Аккаунт {number}: этот проект Flow уже есть в списке.')
        seen.add(flow)
    return extra


def role_of(settings, flow_project_id):
    return next((role for role, url in links(settings)[1:] if project_of(url) == flow_project_id), 'primary')


def note_tab(bridge, instance, flow_project_id, connected, now, account=None, can_open=False, running=False):
    """Remember every live Flow tab, including those that do not own the queue."""
    tabs = bridge.setdefault('tabs', {})
    for key in [key for key, tab in tabs.items() if now - tab['seen'] >= TAB_TTL]:
        del tabs[key]
    first = tabs.get(instance, {}).get('first', now)
    tabs[instance] = {'flow': flow_project_id, 'seen': now, 'first': first, 'connected': bool(connected), 'account': account,
                      'can_open': can_open, 'running': running}
    if len(tabs) > 20:
        del tabs[min(tabs, key=lambda key: tabs[key]['seen'])]


def _live(bridge, now):
    return {key: tab for key, tab in bridge.get('tabs', {}).items()
            if tab['connected'] and now - tab['seen'] < TAB_TTL}


def may_adopt(bridge, settings, instance, flow_project_id, now):
    """Another account takes a free queue only when no main tab is around."""
    if role_of(settings, flow_project_id) == 'primary':
        return True
    if any(key != instance and role_of(settings, tab['flow']) == 'primary' for key, tab in _live(bridge, now).items()):
        return False
    return now - bridge.get('tabs', {}).get(instance, {}).get('first', now) >= 10


def _store(work):
    """An account without video credits still draws pictures, and the other way round."""
    return 'resting_video' if work == 'video' else 'resting'


def _resting(bridge, flow_project_id, now, work='image'):
    entry = bridge.get(_store(work), {}).get(flow_project_id)
    return entry if entry and entry['until'] > now else None


def _rest(bridge, flow_project_id, kind, reason, now):
    bridge.setdefault(_store(kind), {})[flow_project_id] = {
        'until': now + COOLDOWN_SECONDS[kind], 'kind': kind, 'reason': str(reason or '')[:200]}


def user_chose(bridge, flow_project_id, work='image'):
    """The user started the queue in this tab: trust the account again."""
    bridge.get(_store(work), {}).pop(flow_project_id, None)


def animation_command(project_id, scene_ids):
    return {'id': secrets.token_urlsafe(12), 'action': 'start', 'project_id': project_id, 'scene_ids': scene_ids,
            'generation_ids': None, 'images_only': False, 'animations_only': True}


def hand_over(bridge, settings, data, active_project_id, now):
    """Return ``switched`` or the reason, plus ``open_url`` when a tab is missing."""
    kind, instance = data.get('kind'), data.get('adapter_instance_id')
    project_id, flow_id = data.get('project_id'), data.get('flow_project_id')
    if kind not in COOLDOWN_SECONDS or not isinstance(instance, str) or not isinstance(flow_id, str):
        raise DomainError('Некорректный запрос на смену аккаунта Flow.', 400)
    scene_ids = data.get('scene_ids')
    if scene_ids is not None and (not isinstance(scene_ids, list) or not scene_ids or len(scene_ids) > MAX_SCENES
                                  or not all(isinstance(item, str) for item in scene_ids)):
        raise DomainError('Некорректный список кадров для смены аккаунта.', 400)
    if kind == 'video' and not scene_ids:
        raise DomainError('Не указаны кадры, которым нужна анимация.', 400)
    if settings.get('flow_auto_switch') is not True:
        return {'switched': False, 'reason': 'Автоматическая смена аккаунта выключена.'}
    if (bridge['adapter_instance_id'] != instance or bridge['project_id'] != project_id
            or project_id != active_project_id):
        return {'switched': False, 'reason': 'Очередью управляет другая вкладка.'}
    if bridge.get('provider_hold') or bridge.get('command'):
        return {'switched': False, 'reason': 'Очередь ждёт решения пользователя.'}
    role = role_of(settings, flow_id)
    others = [(other, url) for other, url in links(settings) if other != role and project_of(url) not in (None, flow_id)]
    if not others:
        return {'switched': False, 'reason': 'Второй аккаунт Flow не настроен.'}
    _rest(bridge, flow_id, kind, data.get('reason'), now)
    tabs = {key: tab for key, tab in _live(bridge, now).items() if key != instance and tab['flow'] != flow_id}
    # The main queue may run in a project other than the saved link: the tab
    # that handed the work over is then the one to return to.
    previous = (bridge.get('failover') or {}).get('from')
    own = bridge.get('tabs', {}).get(instance, {}).get('account')
    chosen, closed, resting, shared = None, [], [], False
    for other, url in others:
        target = project_of(url)
        # A tab closed a minute ago may still be listed: the freshest one is alive.
        ready = sorted((key for key, tab in tabs.items() if tab['flow'] == target), key=lambda key: -tabs[key]['seen'])
        if other == 'primary' and previous in tabs and role_of(settings, tabs[previous]['flow']) == 'primary':
            ready.insert(0, previous)
        if kind in ('limit', 'video') and ready and own is not None:
            ready = [key for key in ready if tabs[key].get('account') != own]
            if not ready:
                shared = True
                continue
        ready = [key for key in ready if not _resting(bridge, tabs[key]['flow'], now, kind)]
        if ready:
            chosen = ready[0]
            break
        (resting if _resting(bridge, target, now, kind) else closed).append((other, url))
    if chosen is None:
        return {'switched': False, **nobody(closed, resting, shared, kind)}
    command = animation_command(project_id, scene_ids) if kind == 'video' else {'id': secrets.token_urlsafe(12), 'action': 'start', 'project_id': project_id,
               'scene_ids': scene_ids, 'generation_ids': None, 'images_only': data.get('images_only') is True}
    if data.get('batch_stage') == 'scenes':
        command['batch_stage'] = 'scenes'
    if kind == 'video':
        bridge.update(animation_scene_ids=scene_ids, animation_scope_started=False)
    status = f'Очередь передана: {NAMES[other]}.'
    bridge.update(adapter_instance_id=chosen, flow_project_id=tabs[chosen]['flow'], last_seen=now, running=False,
                  active_image_requests=0, active_import_requests=0, status=status, command=command,
                  failover={'from': instance, 'to': chosen, 'to_flow': tabs[chosen]['flow'], 'role': other,
                            'command': command['id'], 'at': now, 'reason': str(data.get('reason') or '')[:200]})
    return {'switched': True, 'account': NAMES[other]}


def nobody(closed, resting, shared, work='image'):
    """Why no other account can continue; a closed one is worth opening."""
    if closed:
        role, url = closed[0]
        return {'reason': f'{NAMES[role].capitalize()} не открыт.', **({'open_url': url} if project_of(url) else {})}
    if shared and not resting:
        return {'reason': SAME_ACCOUNT}
    if work == 'video':
        return {'reason': 'Кредиты на видео закончились и в остальных аккаунтах.'}
    if len(resting) == 1:
        return {'reason': f'{NAMES[resting[0][0]].capitalize()} тоже недавно не отдавал кадры.'}
    return {'reason': 'Остальные аккаунты тоже недавно не отдавали кадры.'}


def take_back(bridge, instance, now):
    """Return the queue if the other tab never picked the command up."""
    move, command = bridge.get('failover'), bridge.get('command')
    if (move and move['from'] == instance and command and command['id'] == move['command']
            and now - move['at'] >= ACK_SECONDS):
        _rest(bridge, move['to_flow'], 'silent', 'Вкладка не приняла очередь.', now)
        bridge.update(adapter_instance_id=instance, failover=None)


def describe(bridge, settings, now):
    """State of every account for the settings window."""
    result = []
    rows = links(settings)
    if len(rows) == 1:
        rows.append(('backup', ''))
    for role, url in rows:
        flow_id = project_of(url)
        tabs = [tab for tab in _live(bridge, now).values() if tab['flow'] == flow_id
                or role == 'primary' and role_of(settings, tab['flow']) == 'primary']
        ids = {tab['flow'] for tab in tabs} | {flow_id}
        rest = next((entry for entry in (_resting(bridge, item, now) for item in ids) if entry), None)
        credits = next((entry for entry in (_resting(bridge, item, now, 'video') for item in ids) if entry), None)
        result.append({'role': role, 'name': NAMES[role], 'configured': bool(flow_id), 'open': bool(tabs),
                       'active': role_of(settings, bridge['flow_project_id']) == role and bool(bridge['flow_project_id']),
                       'resting_seconds': int(rest['until'] - now) if rest else 0,
                       'video_resting_seconds': int(credits['until'] - now) if credits else 0,
                       'reason': rest['reason'] if rest else ''})
    return result
