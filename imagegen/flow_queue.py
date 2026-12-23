"""Flow accounts working side by side and the queue of projects waiting for them.

A *lane* is the bridge state of one Flow account.  Lane 0 is the main account and
is the old single bridge; the others are kept by their Flow project, so changing
the list of accounts never moves work from one tab to another.  They exist only
while several projects may run at once.  There may be more accounts than projects
at once: the spare ones step in when an account runs into its limit.
A queued project is bound to a lane, so its tab keeps that project no matter what
the user opens in the interface.  Everything here runs under ``flow_bridge_v1_lock``.
"""
import json
import logging
import secrets
import threading
import time

from .domain import DomainError
from .flow_accounts import NAMES, TAB_TTL, animation_command, link_account, links, nobody, _live, _rest, _resting, project_of, role_of, user_chose

log = logging.getLogger(__name__)
LANE_TTL = 90
LOST_TAB_SECONDS = 150
SILENCE_SECONDS = 120  # Nobody reported for so long: the computer slept, no tab is to blame.
OPENING_SECONDS = 180  # A Flow tab may load for a minute or two.
SETTLE_SECONDS = 100  # After a start or sleep hidden tabs need a minute to report.
CHECK_TTL = 30
ACK_SECONDS = 240  # A hidden tab may answer only once a minute.
IDLE_SECONDS = 6
MAX_ENTRIES = 200
OPEN_STATES = ('waiting', 'running', 'paused', 'check')


def blank_lane(key=None):
    """``key`` is the Flow project of an additional account; the main lane has none."""
    return {'key': key, 'last_seen': 0, 'project_id': None, 'flow_project_id': None, 'status': '', 'running': False,
            'adapter_connected': False, 'adapter_instance_id': None, 'script_version': None, 'scoped_scene_start': False,
            'command': None, 'last_ack_command_id': None, 'last_ack_at': 0}


def all_lanes(app):
    return [app.flow_bridge_v1, *(getattr(app, 'flow_bridge_extra', None) or {}).values()]


def lanes(app, settings=None):
    """The main lane, the other configured accounts, and removed ones still at work."""
    extra = getattr(app, 'flow_bridge_extra', None)
    if extra is None:
        return [app.flow_bridge_v1]
    settings = settings if settings is not None else app.service.settings()
    keys = [project_of(url) for _, url in links(settings)[1:]] if parallel(settings) > 1 else []
    for key in keys:
        if key not in extra:
            extra[key] = blank_lane(key)
    now = time.time()
    keys += [key for key, lane in extra.items() if key not in keys and (lane.get('assigned') or _busy(lane, now))]
    return [app.flow_bridge_v1, *(extra[key] for key in keys)]


def parallel(settings):
    """How many projects may run at once: never more than there are accounts."""
    wanted = settings.get('flow_parallel_projects')
    return max(1, min(wanted if type(wanted) is int else 1, len(links(settings))))


def lane_of_flow(app, settings, flow_project_id):
    every = lanes(app, settings)
    main = every[0]
    if flow_project_id and main.get('flow_project_id') == flow_project_id and (main.get('assigned') or _busy(main, time.time())):
        return main  # Work started before the list of accounts changed.
    return next((lane for lane in every[1:] if lane.get('key') == flow_project_id), main)


def _alive(lane, now):
    return bool(lane.get('adapter_connected') and lane.get('adapter_instance_id') and now - lane['last_seen'] < LANE_TTL)


def _working(lane):
    return bool(lane.get('running') or lane.get('active_image_requests') or lane.get('active_import_requests') or lane.get('will_resume'))


def _busy(lane, now):
    return now - lane['last_seen'] < LANE_TTL and bool(_working(lane) or lane.get('command'))


def project_on(lane, now=None):
    """The project this lane is bound to or generating right now."""
    if lane.get('assigned'):
        return lane['assigned']['project_id']
    if not _busy(lane, time.time() if now is None else now):
        return None
    if lane.get('command') and not _working(lane):
        return lane['command']['project_id']
    return lane['project_id']


def lane_of_project(app, project_id, now=None, work='image'):
    """Where the project runs; otherwise a free live lane; otherwise the main one."""
    now = time.time() if now is None else now
    every = lanes(app)
    for lane in every:
        if project_on(lane, now) == project_id:
            return lane
    free = [lane for lane in every if _alive(lane, now) and project_on(lane, now) is None]
    home = home_of(app, project_id)
    # An account that recently ran into a limit is the last choice; otherwise a
    # project continues where it was started, for example where its portraits were made.
    free.sort(key=lambda lane: (bool(_resting(every[0], lane.get('flow_project_id'), now, work)),
                                home is None or lane.get('flow_project_id') != home, lane['project_id'] != project_id))
    return free[0] if free else every[0]


def home_of(app, project_id):
    """The Flow project in which this project was generated last."""
    return getattr(getattr(app, 'flow_queue', None), 'homes', {}).get(project_id)


def return_home(app, lane, project_id, now):
    """One project at a time: every tab shares a lane, and it stays with the tab that
    worked last. Before a start give it to the open tab this project belongs to."""
    home = home_of(app, project_id)
    if (not home or home == lane.get('flow_project_id') or len(lanes(app)) > 1 or project_on(lane, now) is not None
            or lane.get('provider_hold') or lane.get('deferred_reference_batches') or _resting(lane, home, now)):
        return
    tabs = {key: tab for key, tab in _live(lane, now).items() if tab['flow'] == home}
    if tabs:
        chosen = max(tabs, key=lambda key: tabs[key]['seen'])
        lane.update(adapter_instance_id=chosen, flow_project_id=home, last_seen=now, account_index=tabs[chosen].get('account'))


def leave_spent_account(app, lane, now):
    """The user starts clips. If this tab has no video credits left, begin in another
    open account; without one, try here again: the credits may have returned."""
    registry, flow = app.flow_bridge_v1, lane.get('flow_project_id')
    if not _resting(registry, flow, now, 'video'):
        return
    settings = app.service.settings()
    listed = {project_of(url) for _, url in links(settings)}
    if len(lanes(app, settings)) == 1 and project_on(lane, now) is None and settings.get('flow_auto_switch') is True:
        tabs = {key: tab for key, tab in _live(lane, now).items() if tab['flow'] in listed and tab['flow'] != flow
                and not _resting(registry, tab['flow'], now, 'video')
                and (tab.get('account') is None or tab['account'] != lane.get('account_index'))}
        if tabs:
            chosen = max(tabs, key=lambda key: tabs[key]['seen'])
            lane.update(adapter_instance_id=chosen, flow_project_id=tabs[chosen]['flow'], last_seen=now,
                        account_index=tabs[chosen].get('account'))
            return
    user_chose(registry, flow, 'video')


def project_for_tab(app, flow_project_id, running, resuming):
    """Project of a Flow tab, or None when it should follow the open project."""
    if not flow_project_id:
        return None
    if not running:
        lane = lane_of_flow(app, app.service.settings(), flow_project_id)
        with app.flow_bridge_v1_lock:
            if lane.get('assigned'):
                running = lane['assigned']['project_id']
            elif lane.get('command') and lane.get('own_project') and lane.get('flow_project_id') == flow_project_id:
                # Otherwise a command for a project that is no longer open is never
                # taken, and the account looks busy for good.
                running = lane['command']['project_id']
            elif resuming and lane.get('last_running') == resuming:
                running = resuming
    if running and app.service.db.one('''SELECT id FROM projects WHERE id=?
            AND NOT EXISTS (SELECT 1 FROM project_trash WHERE project_id=projects.id)''', (running,)):
        return running
    return None


def _occupied(app, lane, now):
    """Counts towards the projects at once; one waiting for the user does not."""
    if _busy(lane, now):
        return True
    row = app.flow_queue.find(lane['assigned']['entry']) if lane.get('assigned') else None
    return row is not None and row['state'] == 'running'


def lane_refusal(app, lane, project_id):
    """Message for a start in a lane that belongs to another project."""
    other = project_on(lane)
    if other == project_id:
        return None
    if other is None:
        every, limit = lanes(app), parallel(app.service.settings())
        at_work = [item for item in every if item is not lane and _occupied(app, item, time.time())]
        if len(every) == 1 or len(at_work) < limit:
            return None
        return (f'Уже идёт столько проектов, сколько разрешено одновременно: {limit}. Поставьте этот проект в очередь: '
                'он начнётся сам. Число проектов меняется в окне очереди.')
    if not (lane.get('assigned') or lane.get('own_project')):
        return None
    row = app.service.db.one('SELECT title FROM projects WHERE id=?', (other,))
    return (f"Flow сейчас делает проект «{(row or {}).get('title') or 'без названия'}». "
            'Он не прервётся. Поставьте этот проект в очередь: он начнётся сам, когда аккаунт освободится.')


def start_command(service, project_id):
    """The same command the start button sends for all frames of a project."""
    command = {'id': secrets.token_urlsafe(12), 'action': 'start', 'project_id': project_id,
               'scene_ids': None, 'generation_ids': None, 'images_only': True, 'batch_stage': 'scenes'}
    project = service.project(project_id)
    if project.get('flow_composition') == 'foreground':
        command['foreground_pairs'] = True
        if project.get('flow_layer_source') == 'direct':
            command['direct_layers'] = True
    return command


def start_problem(service, project_id):
    """Why the frames of a project cannot be started without the user, or None."""
    from .mode_policy import flow_reference_preparation_message, missing_flow_references, requires_scene_portraits, staged_object_references
    detail = service.detail(project_id, for_prompts=True)
    if not detail.get('scenes'):
        return 'В проекте ещё нет кадров.'
    if service._project_profile_type(project_id) == 'forgotten_cities':
        if not service.project_preflight(project_id).get('ok'):
            return 'Сначала закрепите обязательные эталоны.'
    elif staged_object_references(detail):
        missing = missing_flow_references(detail)
        if missing:
            return flow_reference_preparation_message(missing)
    detail = service.detail(project_id)
    if requires_scene_portraits(detail) and any(
            row['kind'] == 'character' and not row['ready'] for row in detail['reference_requirements']):
        return 'Сначала создайте и закрепите портреты персонажей.'
    if not detail['preflight'].get('ok'):
        errors = detail['preflight'].get('errors') or []
        return 'Проверка проекта не пройдена: ' + '; '.join(row.get('message') or row.get('code', '') for row in errors[:3])
    return None


class FlowQueue:
    """The list itself. States: waiting, running, paused, check, done, problem."""

    def __init__(self, service):
        self.service = service
        self.path = service.root / 'flow-queue.json'
        self.paused = False
        self.entries = []
        self.checks = {}
        self.homes = {}
        self.clips = {}  # Project -> frames whose animation waits for an account with credits.
        self.opened = set()  # Flow projects already opened: a tab closed by the user stays closed.
        self.loading = {}  # Flow project -> when it was opened, until its bridge reports.
        self.started = time.time()
        self.page_until = 0  # The page opens tabs in windows of their own: it goes first.
        self.last_tick = self.awake_since = 0
        self.background = True  # Project checks may take seconds: not inside a heartbeat.
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            self.paused = saved.get('paused') is True
            homes, clips = saved.get('homes'), saved.get('clips')
            self.clips = {key: value for key, value in clips.items() if isinstance(value, list) and value} if isinstance(clips, dict) else {}
            self.homes = {key: value for key, value in homes.items() if isinstance(value, str)} if isinstance(homes, dict) else {}
            self.entries = [row for row in saved.get('entries', [])
                            if isinstance(row, dict) and isinstance(row.get('project_id'), str) and isinstance(row.get('id'), str)][:MAX_ENTRIES]
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        from .script_analysis.cache import atomic_json
        try:
            atomic_json(self.path, {'version': 1, 'paused': self.paused, 'entries': self.entries, 'homes': self.homes, 'clips': self.clips})
        except OSError:
            log.warning('Could not save the Flow project queue')

    def restore(self, app):
        """After a server restart a running project returns to its account."""
        settings = self.service.settings()
        others = [project_of(url) for _, url in links(settings)[1:]]
        for row in self.entries:
            old_role = row.pop('role', None)  # Written by the version with two accounts.
            row.setdefault('flow', project_of(settings.get('flow_backup_project_url')) if old_role == 'backup' else None)
            if row.get('state') in ('running', 'paused', 'check'):
                lane = app.flow_bridge_v1
                if row['flow'] in others:
                    lane = app.flow_bridge_extra.setdefault(row['flow'], blank_lane(row['flow']))
                if lane.get('assigned'):
                    row.update(state='waiting', flow=None)
                else:
                    lane['assigned'] = self._binding(row, sent=row['state'] != 'running')

    @staticmethod
    def _binding(row, sent=False):
        return {'entry': row['id'], 'project_id': row['project_id'], 'sent': sent, 'at': time.time(), 'idle_since': None}

    def remember_home(self, project_id, flow_project_id):
        if project_id and flow_project_id and self.homes.get(project_id) != flow_project_id:
            self.homes.pop(project_id, None)
            self.homes[project_id] = flow_project_id
            while len(self.homes) > MAX_ENTRIES:
                del self.homes[next(iter(self.homes))]
            self.save()

    def find(self, entry_id):
        return next((row for row in self.entries if row['id'] == entry_id), None)

    def counts(self):
        ids = list({row['project_id'] for row in self.entries})
        if not ids:
            return {}
        marks = ','.join('?' * len(ids))
        rows = self.service.db.all(f'''SELECT p.id,p.title,COUNT(s.id) AS total,
            SUM(CASE WHEN s.active_generation_id IS NOT NULL THEN 1 ELSE 0 END) AS ready
            FROM projects p LEFT JOIN scenes s ON s.project_id=p.id WHERE p.id IN ({marks})
            AND NOT EXISTS (SELECT 1 FROM project_trash t WHERE t.project_id=p.id) GROUP BY p.id''', ids)
        return {row['id']: {'title': row['title'], 'total': row['total'], 'ready': row['ready'] or 0} for row in rows}

    # -- user actions ---------------------------------------------------
    def add(self, app, project_ids):
        if len(self.entries) + len(project_ids) > MAX_ENTRIES:
            self.entries = [row for row in self.entries if row['state'] in OPEN_STATES]
        added = []
        for project_id in project_ids:
            if any(row['project_id'] == project_id and row['state'] in OPEN_STATES for row in self.entries):
                continue
            self.entries = [row for row in self.entries if row['project_id'] != project_id]
            row = {'id': secrets.token_urlsafe(8), 'project_id': project_id, 'state': 'waiting', 'flow': None,
                   'note': '', 'added': time.time(), 'tries': 0}
            self.checks.pop(project_id, None)
            lane = next((lane for lane in lanes(app) if not lane.get('assigned') and project_on(lane) == project_id), None)
            if lane is not None:
                # Already started by hand: take it under the queue's care.
                row.update(state='running', flow=lane.get('key'), started=time.time())
                lane['assigned'] = self._binding(row, sent=True)
            self.entries.append(row)
            added.append(project_id)
        self.save()
        return added

    def _release(self, app, row):
        for lane in lanes(app):
            if (lane.get('assigned') or {}).get('entry') == row['id']:
                lane['assigned'] = None
                return lane
        return None

    def act(self, app, action, entry_id=None):
        if action in ('hold', 'resume'):
            self.paused = action == 'hold'
        elif action == 'clear':
            self.entries = [row for row in self.entries if row['state'] in OPEN_STATES]
        else:
            row = self.find(entry_id)
            if row is None:
                raise DomainError('Этого проекта уже нет в очереди.', 404)
            lane = next((lane for lane in lanes(app) if (lane.get('assigned') or {}).get('entry') == row['id']), None)
            if action in ('up', 'down', 'first'):
                waiting = [item for item in self.entries if item['state'] == 'waiting']
                if row not in waiting:
                    raise DomainError('Менять порядок можно только у ожидающих проектов.', 409)
                index = waiting.index(row)
                other = 0 if action == 'first' else index + (-1 if action == 'up' else 1)
                if 0 <= other < len(waiting):
                    waiting.insert(other, waiting.pop(index))
                    self.entries = [item for item in self.entries if item['state'] != 'waiting'] + waiting
            elif action == 'remove':
                if lane is not None:
                    if lane.get('running') or lane.get('active_image_requests'):
                        lane['command'] = {'id': secrets.token_urlsafe(12), 'action': 'pause', 'project_id': row['project_id']}
                    elif (lane.get('command') or {}).get('project_id') == row['project_id']:
                        lane['command'] = None
                    lane['assigned'] = None
                self.entries.remove(row)
            elif action == 'pause':
                if lane is None or row['state'] != 'running':
                    raise DomainError('Этот проект сейчас не генерируется.', 409)
                lane['command'] = {'id': secrets.token_urlsafe(12), 'action': 'pause', 'project_id': row['project_id']}
                lane['assigned'].update(sent=True, idle_since=None)
                row.update(state='paused', note='Пауза. Отправленные кадры сохранятся.')
            elif action == 'continue':
                if row['state'] not in ('paused', 'check', 'problem', 'done'):
                    raise DomainError('Этот проект уже в работе или ждёт очереди.', 409)
                if lane is not None:
                    if lane.get('provider_hold'):
                        raise DomainError('Сначала пройдите проверку Google во вкладке этого аккаунта.', 409)
                    if lane.get('command') and lane['command']['action'] == 'pause':
                        lane['command'] = None
                    lane['assigned'].update(sent=bool(lane.get('running')), idle_since=None, at=time.time())
                    row.update(state='running', note='')
                else:
                    self.checks.pop(row['project_id'], None)
                    self.entries.remove(row)
                    row.update(state='waiting', flow=None, note='', tries=0)
                    self.entries.append(row)
            else:
                raise DomainError('Неизвестное действие с очередью.', 400)
        self.save()

    def forget_project(self, app, project_id):
        for lane in all_lanes(app):
            if (lane.get('assigned') or {}).get('project_id') == project_id:
                lane['assigned'] = None
            if (lane.get('command') or {}).get('project_id') == project_id:
                lane['command'] = None
        if self.clips.pop(project_id, None):
            self.save()
        if any(row['project_id'] == project_id for row in self.entries):
            self.entries = [row for row in self.entries if row['project_id'] != project_id]
            self.homes.pop(project_id, None)
            self.save()

    # -- missing tabs ---------------------------------------------------
    def missing_tabs(self, app, settings, now):
        """Closed accounts worth opening now: ``(role, address)`` in the right order."""
        waiting = [row for row in self.entries if row['state'] == 'waiting']
        if self.paused or not waiting or settings.get('flow_open_tabs') is not True:
            return []
        counts = self.counts()
        waiting = [row for row in waiting if (count := counts.get(row['project_id'])) and count['ready'] < count['total']]
        if not waiting:
            return []
        every, limit = lanes(app, settings), parallel(settings)
        main = every[0]
        seen = {tab['flow'] for tab in main.get('tabs', {}).values() if now - tab['seen'] < TAB_TTL}
        if len(every) == 1:
            if seen or _alive(main, now):
                return []  # One project at a time: any open tab will do.
            need = 1
        else:
            ready = [lane for lane in every if _alive(lane, now) and lane.get('own_project') and not lane.get('assigned')
                     and not _busy(lane, now) and not lane.get('provider_hold') and not _resting(main, lane.get('flow_project_id'), now)]
            need = min(limit - sum(_occupied(app, lane, now) for lane in every), len(waiting)) - len(ready)
        closed = []
        for role, url in links(settings):
            flow = project_of(url)
            if not flow or flow in seen or role == 'primary' and _alive(main, now):
                continue
            if now - self.loading.get(flow, 0) < OPENING_SECONDS:
                need -= 1
            elif flow not in self.opened and not _resting(main, flow, now):
                closed.append((role, url))
        homes = [self.homes.get(row['project_id']) for row in waiting]
        closed.sort(key=lambda item: homes.index(project_of(item[1])) if project_of(item[1]) in homes else len(homes))
        return closed[:max(0, need)]

    def note_opened(self, flow, now):
        self.opened.add(flow)
        self.loading[flow] = now

    def open_from_page(self, app, settings, now, opened=(), failed=()):
        """The user has just started something: which tabs the page should open."""
        flows = {role: project_of(url) for role, url in links(settings)}
        if opened or failed:
            for role in opened:
                if flows.get(role):
                    self.note_opened(flows[role], now)
            for role in failed:  # The browser blocked the window: a bridge tab may do it.
                self.opened.discard(flows.get(role))
                self.loading.pop(flows.get(role), None)
                self.page_until = self.started = self.awake_since = 0
            return []
        self.opened = {flow for flow, at in self.loading.items() if now - at < OPENING_SECONDS}
        result = self.missing_tabs(app, settings, now)
        for _, url in result:
            self.note_opened(project_of(url), now)
        return [{'role': role, 'name': NAMES[role], 'url': url} for role, url in result]

    def open_from_tab(self, app, settings, instance, now):
        """Address for the bridge tab that has just reported, or None."""
        if now < self.page_until or now - max(self.started, self.awake_since) < SETTLE_SECONDS:
            return None
        helpers = {key: tab for key, tab in _live(app.flow_bridge_v1, now).items() if tab.get('can_open')}
        # A new tab covers the old one: do not cover a tab at work if another can do it.
        if instance not in helpers or helpers[instance]['running'] and not all(tab['running'] for tab in helpers.values()):
            return None
        for _, url in self.missing_tabs(app, settings, now)[:1]:
            self.note_opened(project_of(url), now)
            return url
        return None

    # -- scheduler ------------------------------------------------------
    def tick(self, app, settings, now):
        """Called from every heartbeat and from the queue window."""
        if now - self.last_tick >= SILENCE_SECONDS:
            self.awake_since = now if self.last_tick else 0
        self.last_tick = now
        for tab in app.flow_bridge_v1.get('tabs', {}).values():
            if tab['seen'] >= self.loading.get(tab['flow'], now + 1):
                del self.loading[tab['flow']]
        if self.clips and not self.paused:
            self._dispatch_clips(app, settings, now)
        if not any(row['state'] in OPEN_STATES for row in self.entries):
            return
        before = json.dumps([self.paused, self.entries], sort_keys=True)
        counts = self.counts()
        for row in list(self.entries):
            if row['project_id'] not in counts:
                self._release(app, row)
                self.entries.remove(row)
        every, limit = lanes(app, settings), parallel(settings)
        for lane in every:
            if lane.get('assigned'):
                self._watch(lane, every[0], counts, now)
        idle = [lane for lane in every if not lane.get('assigned')]
        while idle and sum(_occupied(app, item, now) for item in every) < limit:
            # The next project goes to the account it was started in, if that one is
            # free; otherwise to an account no other waiting project belongs to.
            homes = [self.homes.get(row['project_id']) for row in self.entries if row['state'] == 'waiting']
            flows = [lane.get('flow_project_id') for lane in idle]
            index = min(range(len(idle)), key=lambda i: (flows[i] != homes[0], flows[i] in homes[1:]) if homes else (False, False))
            self._dispatch(idle.pop(index), every, counts, now)
        if json.dumps([self.paused, self.entries], sort_keys=True) != before:
            self.save()

    def _dispatch_clips(self, app, settings, now):
        for project_id, scene_ids in list(self.clips.items()):
            lane = clip_lane(app, settings, project_id, now)
            if lane is None:
                continue
            del self.clips[project_id]
            send_clips(lane, project_id, scene_ids)
            self.save()

    def _watch(self, lane, registry, counts, now):
        bound = lane['assigned']
        row = self.find(bound['entry'])
        if row is None:
            lane['assigned'] = None
            return
        if now - max(lane['last_seen'], bound['at'], self.awake_since) >= LOST_TAB_SECONDS:
            # Paused by the user or by Google: nobody else may pick it up.
            if row['state'] == 'running':
                self._requeue(lane, row, 'Вкладка Flow закрыта. Проект снова ждёт очереди.')
            return
        command = lane.get('command')
        if command and command['project_id'] == row['project_id']:
            bound['idle_since'] = None
            if now - bound['at'] >= ACK_SECONDS and command['action'] == 'start':
                lane['command'] = None
                lane['skip_until'] = now + 300
                self._requeue(lane, row, 'Вкладка Flow не приняла проект. Обновите её (F5).')
            return
        if lane.get('provider_hold'):
            row.update(state='check', note='Google просит проверку. Пройдите её во вкладке этого аккаунта.')
            return
        working = _working(lane)
        if working and lane['project_id'] == row['project_id']:
            bound.update(sent=True, idle_since=None)
            if row['state'] != 'paused' or lane.get('running') and not str(lane.get('status', '')).startswith('Пауза'):
                row.update(state='running', note='')
            return
        if working or not _alive(lane, now):
            return
        if row['state'] == 'paused' and bound['sent']:
            return
        if not bound['sent']:
            self._send(lane, row, now)
            return
        if row['state'] == 'check':
            # The check is over; carry on with the same project.
            bound['sent'] = False
            row.update(state='running', note='')
            return
        if bound['idle_since'] is None:
            bound['idle_since'] = now
            return
        if now - bound['idle_since'] < IDLE_SECONDS:
            return
        status = str(lane.get('status', ''))
        count = counts[row['project_id']]
        missing = count['total'] - count['ready']
        if not missing:
            row.update(state='done', note='', finished=now)
            lane['assigned'] = None
            user_chose(registry, lane.get('flow_project_id'))  # The account delivers again.
        elif status.startswith(('Очередь на паузе', 'Пауза')):
            row.update(state='paused', note='Пауза на панели моста.')
        elif row.get('missing') is None or missing < row['missing'] or row.get('tries', 0) < 1:
            # Something was made since the last start (or this is the first
            # stop): one more pass is cheaper than asking the user.
            row.update(tries=0 if row.get('missing') is not None and missing < row['missing'] else row.get('tries', 0) + 1, missing=missing)
            bound.update(sent=False, idle_since=None, at=now)
        else:
            row.update(state='problem', note=f'Не хватает кадров: {missing}. {status}'[:300], finished=now)
            lane['assigned'] = None

    def _requeue(self, lane, row, note):
        lane['assigned'] = None
        self.entries.remove(row)
        row.update(state='waiting', flow=None, note=note)
        first = next((i for i, item in enumerate(self.entries) if item['state'] == 'waiting'), len(self.entries))
        self.entries.insert(first, row)

    def _send(self, lane, row, now):
        lane['command'] = start_command(self.service, row['project_id'])
        lane['animation_scene_ids'] = None
        lane['animation_scope_started'] = False
        lane['assigned'].update(sent=True, idle_since=None, at=now)

    def _dispatch(self, lane, every, counts, now):
        if self.paused or not _alive(lane, now) or _busy(lane, now) or lane.get('provider_hold'):
            return
        if not lane.get('own_project') or lane.get('skip_until', 0) > now:
            return
        # With a single account the bridge itself waits out a limit.
        if len(every) > 1 and _resting(every[0], lane.get('flow_project_id'), now):
            return
        elsewhere = {project_on(item, now) for item in every if item is not lane}
        for row in [item for item in self.entries if item['state'] == 'waiting' and item['project_id'] not in elsewhere]:
            count = counts[row['project_id']]
            if count['total'] and count['ready'] == count['total']:
                row.update(state='done', note='Все кадры уже были готовы.', finished=now)
                continue
            checked = self._check(row['project_id'], now)
            if checked is None:
                return
            problem = checked[0]
            if problem:
                row.update(state='problem', note=problem[:300], finished=now)
                continue
            row.update(state='running', flow=lane.get('key'), note='', started=now, tries=0, missing=None)
            lane['assigned'] = self._binding(row)
            lane['assigned']['at'] = now
            self._send(lane, row, now)
            return

    def _check(self, project_id, now):
        """(problem,) when known; otherwise start finding out and return None."""
        known = self.checks.get(project_id)
        if known and known[1] is not None and now - known[1] < CHECK_TTL:
            del self.checks[project_id]
            return (known[0],)
        if known and known[1] is None:
            return None

        def work():
            try:
                problem = start_problem(self.service, project_id)
            except DomainError as error:
                problem = str(error)
            except Exception:
                log.exception('Could not check a queued project')
                problem = 'Не удалось проверить проект. Откройте его и посмотрите замечания.'
            self.checks[project_id] = (problem, time.time())
        self.checks[project_id] = (None, None)
        if self.background:
            threading.Thread(target=work, name='flow-queue-check', daemon=True).start()
            return None
        work()
        return (self.checks.pop(project_id)[0],)

    def view(self, app, settings, now):
        counts = self.counts()
        every = lanes(app, settings)
        # One project at a time travels between the accounts inside the main lane.
        name = lambda lane: role_of(settings, lane.get('key') or (lane.get('flow_project_id') if len(every) == 1 else None))
        entries = []
        for row in self.entries:
            count = counts.get(row['project_id'])
            if count is None:
                continue
            lane = next((lane for lane in every if (lane.get('assigned') or {}).get('entry') == row['id']), None)
            entries.append({'id': row['id'], 'project_id': row['project_id'], 'state': row['state'], 'note': row.get('note') or '',
                            'title': count['title'], 'ready': count['ready'], 'total': count['total'],
                            'account': NAMES[name(lane)] if lane is not None else None,
                            'status': str(lane.get('status', ''))[:300] if lane is not None and row['state'] == 'running' else ''})
        tabs = []
        for lane in every:
            rest = _resting(every[0], lane.get('flow_project_id'), now)
            role = name(lane)
            tabs.append({'role': role, 'name': NAMES[role], 'open': _alive(lane, now), 'outdated': _alive(lane, now) and not lane.get('own_project'),
                         'project_id': project_on(lane, now), 'running': bool(lane.get('running')) and _alive(lane, now), 'provider_hold': bool(lane.get('provider_hold')),
                         'opening': not _alive(lane, now) and now - self.loading.get(_flow_of(lane, settings), 0) < OPENING_SECONDS,
                         'resting_seconds': int(rest['until'] - now) if rest else 0,
                         'video_resting': bool(_resting(every[0], lane.get('flow_project_id'), now, 'video'))})
        same = _same_account(every[0], settings, now)
        return {'same_account': [NAMES[role] for role in same], 'paused': self.paused, 'parallel': parallel(settings),
                'configured': len(links(settings)),
                'helper': any(tab.get('can_open') for tab in _live(every[0], now).values()), 'entries': entries, 'accounts': tabs}


def _flow_of(lane, settings):
    return lane.get('key') or project_of(settings.get('flow_project_url'))


def _same_account(registry, settings, now):
    """The first two listed accounts that are in fact one Google account."""
    reported = {tab['flow']: tab.get('account') for tab in _live(registry, now).values()}
    if _alive(registry, now):
        reported.setdefault(project_of(settings.get('flow_project_url')), registry.get('account_index'))
    rows = [(role, reported.get(project_of(url)), link_account(url)) for role, url in links(settings)]
    for index, (role, open_number, link_number) in enumerate(rows):
        for other, other_open, other_link in rows[index + 1:]:
            # What the open tabs report is more certain than the saved links.
            pair = (open_number, other_open) if None not in (open_number, other_open) else (link_number, other_link)
            if pair[0] is not None and pair[0] == pair[1]:
                return [role, other]
    return []


def clip_lane(app, settings, project_id, now, tired=None):
    """A free open account that still has video credits."""
    every = lanes(app, settings)
    if tired is None and any(project_on(lane, now) == project_id and _busy(lane, now) for lane in every):
        return None  # Its pictures are being made: one tab at a time for a project.
    if tired is None and sum(_occupied(app, lane, now) for lane in every) >= parallel(settings):
        return None
    free = [lane for lane in every if lane is not tired and _alive(lane, now) and lane.get('own_project')
            and lane.get('animations_only') and project_on(lane, now) is None and not lane.get('provider_hold')
            and not _resting(every[0], lane.get('flow_project_id'), now, 'video')
            and not (tired and None not in (tired.get('account_index'), lane.get('account_index'))
                     and tired['account_index'] == lane['account_index'])]
    return free[0] if free else None


def send_clips(lane, project_id, scene_ids):
    lane.update(command=animation_command(project_id, scene_ids), animation_scene_ids=scene_ids, animation_scope_started=False)
    if lane.get('last_running') != project_id:
        lane['last_running'] = None


def hand_clips(app, settings, data, lane, now):
    """The account has spent its video credits: another one animates the rest."""
    from .domain import MAX_SCENES
    scene_ids, project_id = data.get('scene_ids'), data.get('project_id')
    if not isinstance(scene_ids, list) or not 1 <= len(scene_ids) <= MAX_SCENES or not all(isinstance(item, str) for item in scene_ids):
        raise DomainError('Не указаны кадры, которым нужна анимация.', 400)
    every, addresses = lanes(app, settings), dict(links(settings))
    same = lambda other: None not in (lane.get('account_index'), other.get('account_index')) and lane['account_index'] == other['account_index']
    for tired in [lane, *(other for other in every if other is not lane and same(other))]:
        _rest(every[0], tired.get('flow_project_id'), 'video', data.get('reason'), now)
    chosen = clip_lane(app, settings, project_id, now, tired=lane)
    if chosen is not None:
        send_clips(chosen, project_id, scene_ids)
        lane.update(running=False, active_image_requests=0, active_import_requests=0)
        return {'switched': True, 'account': NAMES[role_of(settings, chosen.get('key'))]}
    closed, resting, later = [], [], False
    for other in every:
        if other is lane:
            continue
        role = role_of(settings, other.get('key'))
        flow = other.get('flow_project_id') or other.get('key') or project_of(addresses['primary'])
        if _resting(every[0], flow, now, 'video'):
            resting.append((role, ''))
        elif _alive(other, now):
            later = True  # Busy with another project or waiting for the user.
        elif data.get('wait') is not True:
            closed.append((role, addresses.get(role, '')))
    if closed or not later:
        return {'switched': False, **nobody(closed, resting, False, 'video')}
    app.flow_queue.clips[project_id] = scene_ids
    app.flow_queue.save()
    lane.update(running=False, active_image_requests=0, active_import_requests=0)
    return {'switched': True, 'account': 'первый освободившийся аккаунт'}


def hand_to_queue(app, settings, data, now):
    """With several projects at once a tired account returns its project to the queue."""
    every = lanes(app, settings)
    flow_id, instance, project_id = data.get('flow_project_id'), data.get('adapter_instance_id'), data.get('project_id')
    lane = lane_of_flow(app, settings, flow_id)
    if settings.get('flow_auto_switch') is not True:
        return {'switched': False, 'reason': 'Автоматическая смена аккаунта выключена.'}
    if lane['adapter_instance_id'] != instance or lane['project_id'] != project_id:
        return {'switched': False, 'reason': 'Очередью управляет другая вкладка.'}
    if lane.get('provider_hold') or lane.get('command') or data.get('scene_ids') and data.get('kind') != 'video':
        return {'switched': False, 'reason': 'Очередь ждёт решения пользователя.'}
    if data.get('kind') == 'video':
        return hand_clips(app, settings, data, lane, now)
    if data.get('kind') not in ('limit', 'silent'):
        raise DomainError('Некорректный запрос на смену аккаунта Flow.', 400)
    addresses = dict(links(settings))
    ready, closed, resting, twins = [], [], [], []
    for other in every:
        if other is lane:
            continue
        role = role_of(settings, other.get('key'))
        if not _alive(other, now):
            rest = _resting(every[0], other.get('key') or project_of(addresses['primary']), now)
            (resting if rest else closed).append((role, addresses.get(role, '')))
        elif data['kind'] == 'limit' and lane.get('account_index') is not None and lane['account_index'] == other.get('account_index'):
            twins.append(other)
        elif _resting(every[0], other.get('flow_project_id'), now) or other.get('provider_hold'):
            resting.append((role, ''))
        else:
            ready.append((other, role))
    if not ready:
        return {'switched': False, **nobody(closed, resting, bool(twins))}
    _rest(every[0], flow_id, data['kind'], data.get('reason'), now)
    for twin in twins:  # The same Google account in another tab has the same limit.
        _rest(every[0], twin.get('flow_project_id'), data['kind'], data.get('reason'), now)
    # A free account continues at once, a busy one when its project is ready.
    free = [role for other, role in ready if project_on(other, now) is None]
    queue = app.flow_queue
    row = queue.find((lane.get('assigned') or {}).get('entry'))
    if row is None:
        lane['assigned'] = None
        row = next((item for item in queue.entries if item['project_id'] == project_id and item['state'] in OPEN_STATES), None)
        if row is None:
            row = {'id': secrets.token_urlsafe(8), 'project_id': project_id, 'added': now, 'tries': 0}
            queue.entries.append(row)
    queue._requeue(lane, row, 'Аккаунт перестал отдавать кадры. Продолжит другой, когда освободится.')
    lane.update(running=False, active_image_requests=0, active_import_requests=0)
    queue.save()
    return {'switched': True, 'account': NAMES[free[0]] if free else 'первый освободившийся аккаунт'}


__all__ = ['FlowQueue', 'all_lanes', 'blank_lane', 'hand_to_queue', 'lane_of_flow', 'lane_of_project', 'lanes', 'parallel', 'project_for_tab', 'project_on', 'start_problem']
