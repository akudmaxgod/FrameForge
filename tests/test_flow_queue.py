import unittest
from unittest.mock import patch
from tests import test_veo_animation as fixtures
from imagegen.domain import DomainError
from imagegen.flow_queue import FlowQueue

MAIN = 'https://flow.google.com/project/main-flow/tool/t1'
BACKUP = 'https://flow.google.com/u/1/project/backup-flow/tool/t2?mode=APP'
THIRD = 'https://flow.google.com/u/2/project/third-flow/tool/t3'


class FlowQueueTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.TestVeoAnimationPlan(); self.fixture.setUp(); self.addCleanup(self.fixture.tearDown)
        self.app = self.fixture.app; self.fixture.service = self.app.service
        self.pids = [self.fixture._create_sample_project(2) for _ in range(4)]
        self.app.dispatch('POST', '/api/projects/current', {'project_id': self.pids[3]})
        self.app.service.save_settings({'flow_project_url': MAIN, 'flow_backup_project_url': BACKUP, 'flow_parallel_projects': 2})
        self.app.flow_queue.background = False
        self.app.flow_queue.started = 0
        self.now = 1000.0
        self.tabs = {'main': 'main-flow', 'back': 'backup-flow'}
        self.state = {name: {'project': None, 'running': False, 'ack': None, 'status': '', 'last': None} for name in self.tabs}
        for target in ('imagegen.server.time.time',):
            clock = patch(target, side_effect=lambda: self.now); clock.start(); self.addCleanup(clock.stop)
        check = patch('imagegen.flow_queue.start_problem', side_effect=lambda service, pid: self.problems.get(pid)); check.start(); self.addCleanup(check.stop)
        self.problems, self.done = {}, set()
        real = FlowQueue.counts
        counts = patch.object(FlowQueue, 'counts', lambda queue: {
            pid: {**row, 'ready': row['total'] if pid in self.done else 0} for pid, row in real(queue).items()})
        counts.start(); self.addCleanup(counts.stop)

    def use_three(self, parallel):
        self.app.service.save_settings({'flow_extra_project_urls': [THIRD], 'flow_parallel_projects': parallel})
        self.tabs['third'] = 'third-flow'
        self.state['third'] = {'project': None, 'running': False, 'ack': None, 'status': '', 'last': None}
        return ('main', 'back', 'third')

    def test_number_of_projects_changes_while_something_is_generated(self):
        service = self.app.service
        with service.db.transaction() as db:
            gid = service.insert_generation(db, self.pids[0], 'analysis', {})
            db.execute("UPDATE generations SET state='running' WHERE id=?", (gid,))
        self.assertEqual(service.save_settings({'flow_parallel_projects': 1})['flow_parallel_projects'], 1)
        service.save_settings({'flow_parallel_projects': 2})
        self.assertEqual(self.app.dispatch('GET', '/api/flow-queue', {})['parallel'], 2)
        with self.assertRaises(DomainError):
            service.save_settings({'flow_parallel_projects': 1, 'image_backend': 'flow'})

    def running(self):
        return {name: tab['project'] for name, tab in self.state.items() if tab['running']}

    def limit(self, name, **changes):
        answer = self.app.dispatch('POST', '/api/bridge/v1/failover', {'project_id': self.state[name]['project'],
            'flow_project_id': self.tabs[name], 'adapter_instance_id': name, 'kind': 'limit', 'reason': 'лимит', **changes})
        if answer['switched']:
            self.state[name].update(running=False)
        return answer

    def current(self, name):
        tab = self.state[name]
        query = {'tab_flow': [self.tabs[name]]}
        if tab['running']:
            query['tab_running'] = [tab['project']]
        return self.app.dispatch('GET', '/api/projects/current', None, query, client='google-flow')['project_id']

    def beat(self, name, **changes):
        """One cycle of the real bridge: read the project, report, obey."""
        tab = self.state[name]; self.now += 2.5
        project = self.current(name)
        if tab['running'] and project != tab['project']:
            tab['running'] = False
        answer = self.app.dispatch('POST', '/api/bridge/v1/heartbeat', {
            'project_id': project, 'flow_project_id': self.tabs[name], 'adapter_instance_id': name, 'adapter_connected': True,
            'scoped_scene_start': True, 'staged_image_batch': True, 'images_only': True, 'quota_admission': True, 'own_project': True,
            'running': tab['running'], 'status': tab['status'], 'ack_command_id': tab['ack'], 'image_concurrency': 12, **changes})
        command = answer['command']
        if command and command['id'] != tab['last'] and command['project_id'] == project:
            tab.update(last=command['id'], ack=command['id'])
            if command['action'] == 'start':
                tab.update(running=True, project=project, status='Работаю')
            elif command['action'] == 'pause':
                tab.update(running=False, status='Очередь на паузе. Можно продолжить с того же места.')
        return answer

    def beats(self, count=3, names=('main', 'back')):
        for _ in range(count):
            for name in names:
                self.beat(name)

    def add(self, *pids):
        return self.app.dispatch('POST', '/api/flow-queue/add', {'project_ids': list(pids)})

    def act(self, action, pid=None):
        entry = next((row['id'] for row in self.view()['entries'] if row['project_id'] == pid), None)
        return self.app.dispatch('POST', '/api/flow-queue/act', {'action': action, 'id': entry})

    def view(self):
        return self.app.dispatch('GET', '/api/flow-queue', None)

    def states(self):
        rows = {row['project_id']: row['state'] for row in self.view()['entries']}
        return [rows.get(pid) for pid in self.pids]

    def finish(self, name, frames=True):
        tab = self.state[name]
        if frames:
            self.done.add(tab['project'])
        tab.update(running=False, status='Очередь завершена.')

    def test_two_projects_run_and_the_third_waits_for_a_free_account(self):
        self.beats(); self.add(*self.pids[:3]); self.beats()
        self.assertEqual(['running', 'running', 'waiting', None], self.states())
        self.assertEqual(set(self.pids[:2]), {self.state['main']['project'], self.state['back']['project']})
        first = self.state['back']['project']
        self.finish('back'); self.beats(8)
        self.assertEqual('done', self.states()[self.pids.index(first)])
        self.assertEqual('running', self.states()[2])
        self.assertEqual(self.pids[2], self.state['back']['project'])
        self.assertTrue(self.state['main']['running'])

    def test_opening_another_project_does_not_touch_running_tabs(self):
        self.beats(); self.add(*self.pids[:2]); self.beats()
        for pid in self.pids:
            self.app.dispatch('POST', '/api/projects/current', {'project_id': pid}); self.beats(2)
        self.assertTrue(self.state['main']['running'] and self.state['back']['running'])
        self.assertEqual(['running', 'running', None, None], self.states())

    def test_a_manual_run_keeps_its_project_and_the_next_start_is_sent_to_the_queue(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        self.state['main'].update(running=True, project=self.pids[3]); self.beats(names=('main',))
        self.app.dispatch('POST', '/api/projects/current', {'project_id': self.pids[0]}); self.beats(names=('main',))
        self.assertTrue(self.state['main']['running'])
        with self.assertRaisesRegex(DomainError, 'в очередь'):
            self.app.dispatch('POST', '/api/bridge/v1/command', {'action': 'start', 'project_id': self.pids[0]})
        self.add(self.pids[0], self.pids[3])
        self.assertEqual(['waiting', None, None, 'running'], self.states())
        self.finish('main'); self.beats(8, names=('main',))
        self.assertEqual(['running', None, None, 'done'], self.states())

    def test_one_project_never_runs_in_two_accounts(self):
        self.beats(); self.add(self.pids[0]); self.add(self.pids[0]); self.beats(6)
        self.assertEqual(1, sum(tab['running'] for tab in self.state.values()))
        self.assertEqual(1, len(self.view()['entries']))

    def test_problem_project_does_not_block_the_rest(self):
        self.problems[self.pids[0]] = 'Нет портретов.'
        self.beats(); self.add(*self.pids[:3]); self.beats()
        self.assertEqual(['problem', 'running', 'running', None], self.states())
        self.assertIn('портретов', self.view()['entries'][0]['note'])
        self.problems.clear(); self.act('continue', self.pids[0])
        self.assertEqual('waiting', self.states()[0])

    def test_missing_frames_get_one_more_pass_then_a_problem(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        self.beats(names=('main',)); self.add(self.pids[0], self.pids[1]); self.beats(names=('main',))
        starts = self.state['main']['last']
        self.finish('main', frames=False); self.beats(8, names=('main',))
        self.assertTrue(self.state['main']['running']); self.assertNotEqual(starts, self.state['main']['last'])
        self.finish('main', frames=False); self.beats(8, names=('main',))
        self.assertEqual(['problem', 'running'], self.states()[:2])

    def test_pause_continue_remove(self):
        self.beats(); self.add(*self.pids[:3]); self.beats()
        self.act('pause', self.pids[0]); self.beats(4)
        self.assertEqual(['paused', 'running', 'waiting', None], self.states())
        self.act('continue', self.pids[0]); self.beats(4)
        self.assertEqual('running', self.states()[0])
        self.act('remove', self.pids[0]); self.beats(6)
        self.assertEqual([None, 'running', 'running', None], self.states())

    def test_order_hold_and_clear(self):
        self.beats(); self.act('hold'); self.add(*self.pids[:3]); self.beats()
        self.assertEqual(['waiting'] * 3, self.states()[:3])
        self.act('first', self.pids[2]); self.act('down', self.pids[2])
        self.assertEqual([self.pids[0], self.pids[2], self.pids[1]], [row['project_id'] for row in self.view()['entries']])
        self.act('resume'); self.beats()
        self.assertEqual(['running', 'waiting', 'running'], self.states()[:3])

    def test_exhausted_account_gives_its_project_to_the_other_one(self):
        self.beats(); self.add(*self.pids[:3]); self.beats()
        lost = self.state['main']['project']
        answer = self.app.dispatch('POST', '/api/bridge/v1/failover', {'project_id': lost, 'flow_project_id': 'main-flow',
            'adapter_instance_id': 'main', 'kind': 'limit', 'reason': 'лимит'})
        self.assertTrue(answer['switched'])
        self.state['main'].update(running=False); self.beats(8)
        self.assertFalse(self.state['main']['running'])
        self.assertEqual('waiting', self.states()[self.pids.index(lost)])
        self.finish('back'); self.beats(8)
        self.assertEqual(lost, self.state['back']['project'])
        self.now += 3600; self.beats(2)
        self.assertTrue(self.state['main']['running'])

    def test_google_check_stops_only_its_own_account(self):
        self.beats(); self.add(*self.pids[:3]); self.beats()
        self.state['main'].update(running=False)
        for _ in range(4):
            self.beat('main', provider_hold=True); self.beat('back')
        self.assertEqual(1, self.states().count('check')); self.assertTrue(self.state['back']['running'])
        self.assertEqual('waiting', self.states()[2])
        self.beats(4)
        self.assertTrue(self.state['main']['running'])

    def test_closed_tab_returns_the_project_to_the_front(self):
        self.beats(); self.add(*self.pids[:3]); self.beats()
        lost = self.state['back']['project']
        for _ in range(80):
            self.beat('main')
        self.assertEqual('waiting', self.states()[self.pids.index(lost)])
        self.finish('main'); self.beats(6, names=('main',))
        self.assertEqual(lost, self.state['main']['project'])

    def test_restart_keeps_the_queue(self):
        self.beats(); self.add(*self.pids[:3]); self.beats()
        self.app.flow_bridge_v1 = {**self.app.flow_bridge_v1, 'last_seen': 0, 'running': False, 'command': None, 'assigned': None, 'adapter_instance_id': None, 'adapter_connected': False}
        self.app.flow_bridge_extra = {}
        self.app.flow_queue = FlowQueue(self.app.service); self.app.flow_queue.background = False; self.app.flow_queue.restore(self.app)
        self.assertEqual(['running', 'running', 'waiting', None], self.states())
        self.beats(6)
        self.assertEqual(['running', 'running', 'waiting', None], self.states())
        self.assertTrue(self.state['main']['running'] and self.state['back']['running'])

    def reload(self, name):
        self.tabs[name + '2'] = self.tabs[name]
        self.state[name + '2'] = {'project': None, 'running': False, 'ack': None, 'status': '', 'last': None}

    def test_reloaded_idle_tab_takes_the_queue_quickly(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        self.beats(names=('main',)); self.reload('main'); self.add(self.pids[0]); self.beats(8, names=('main2',))
        self.assertTrue(self.state['main2']['running'])

    def test_new_command_is_not_kept_for_a_tab_that_never_saw_it(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        self.beats(names=('main',)); self.add(self.pids[0]); self.beats(2, names=('main',))
        self.finish('main'); self.beats(5, names=('main',)); self.now += 12
        self.add(self.pids[1]); self.reload('main'); self.beats(5, names=('main2',))
        self.assertEqual({'main2': self.pids[1]}, self.running())

    def test_second_tab_waits_while_the_first_may_have_taken_the_command(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        self.beats(names=('main',)); self.add(self.pids[0]); self.beat('main')
        self.assertTrue(self.state['main']['running'])  # Taken, not confirmed yet.
        self.reload('main'); self.beats(12, names=('main2',))
        self.assertFalse(self.state['main2']['running'])

    def test_two_tabs_of_one_google_account_share_the_limit(self):
        self.assertFalse(self.view()['same_account'])  # The links name accounts 0 and 1.
        for _ in range(3):
            self.beat('main', account_index=1); self.beat('back', account_index=1)
        self.assertTrue(self.view()['same_account'])
        self.add(self.pids[0])
        for _ in range(3):
            self.beat('main', account_index=1); self.beat('back', account_index=1)
        busy = self.state['main'] if self.state['main']['running'] else self.state['back']
        name = 'main' if busy is self.state['main'] else 'back'
        answer = self.app.dispatch('POST', '/api/bridge/v1/failover', {'project_id': self.pids[0], 'flow_project_id': self.tabs[name],
            'adapter_instance_id': name, 'kind': 'limit', 'reason': 'лимит'})
        self.assertFalse(answer['switched']); self.assertIn('одном аккаунте', answer['reason'])

    def test_three_accounts_make_three_projects(self):
        names = self.use_three(3)
        self.beats(names=names); self.add(*self.pids); self.beats(names=names)
        self.assertEqual(['running', 'running', 'running', 'waiting'], self.states())
        self.assertEqual(set(self.pids[:3]), set(self.running().values()))
        self.assertEqual(3, len(self.running()))
        self.finish('third'); self.beats(8, names=names)
        self.assertEqual(self.pids[3], self.running()['third'])

    def test_the_spare_account_waits_and_takes_over_at_a_limit(self):
        names = self.use_three(2)
        self.beats(names=names); self.add(*self.pids[:3]); self.beats(6, names=names)
        self.assertEqual({'main', 'back'}, set(self.running()))
        lost = self.running()['main']
        answer = self.limit('main')
        self.assertTrue(answer['switched']); self.assertEqual('аккаунт 3', answer['account'])
        self.beats(6, names=names)
        self.assertEqual(lost, self.running()['third']); self.assertEqual({'back', 'third'}, set(self.running()))
        self.now += 3600; self.beats(8, names=names)  # The first one has rested; two are at work already.
        self.assertEqual({'back', 'third'}, set(self.running()))

    def test_sleep_of_the_computer_does_not_start_projects_twice(self):
        names = self.use_three(3)
        self.beats(names=names); self.add(*self.pids[:2]); self.beats(6, names=names)
        before = self.running(); self.assertEqual(2, len(before))
        self.now += 7200; self.beats(10, names=names)
        self.assertEqual(before, self.running())

    def test_a_closed_spare_account_is_offered_for_opening(self):
        self.use_three(2); self.beats(); self.add(self.pids[0], self.pids[1]); self.beats()
        self.assertTrue(self.limit('main')['switched'])  # The second one is open and will continue.
        self.assertEqual(THIRD, self.limit('back')['open_url'])

    def test_a_manual_start_does_not_exceed_the_limit(self):
        names = self.use_three(2)
        self.beats(names=names); self.add(self.pids[0], self.pids[1]); self.beats(names=names)
        with self.assertRaisesRegex(DomainError, 'в очередь'):
            self.app.dispatch('POST', '/api/bridge/v1/command', {'action': 'start', 'project_id': self.pids[3]})

    def test_removing_an_account_keeps_running_projects_in_their_tabs(self):
        names = self.use_three(3)
        self.beats(names=names); self.add(*self.pids[:3]); self.beats(names=names)
        before = self.running()
        self.app.service.save_settings({'flow_backup_project_url': THIRD, 'flow_extra_project_urls': [], 'flow_parallel_projects': 2})
        self.beats(6, names=names)
        self.assertEqual(before, self.running())
        self.app.service.save_settings({'flow_project_url': THIRD, 'flow_backup_project_url': MAIN})
        self.beats(6, names=names)
        self.assertEqual(before, self.running())
        self.assertEqual(['running'] * 3, self.states()[:3])

    def test_restart_returns_each_project_to_its_own_account(self):
        names = self.use_three(3)
        self.beats(names=names); self.add(*self.pids[:3]); self.beats(names=names)
        before = self.running()
        from imagegen.flow_queue import blank_lane
        self.app.flow_bridge_v1, self.app.flow_bridge_extra = blank_lane(), {}
        self.app.flow_queue = FlowQueue(self.app.service); self.app.flow_queue.background = False; self.app.flow_queue.restore(self.app)
        self.beats(6, names=names)
        self.assertEqual(before, self.running()); self.assertEqual(['running'] * 3, self.states()[:3])

    def test_queue_saved_by_the_two_account_version_is_restored(self):
        queue = FlowQueue(self.app.service); queue.background = False
        queue.entries = [{'id': 'a', 'project_id': self.pids[0], 'state': 'running', 'role': 'backup', 'note': '', 'tries': 0}]
        self.app.flow_queue = queue; queue.restore(self.app); self.beats(6)
        self.assertEqual({'back': self.pids[0]}, self.running())

    def test_tabs_of_one_google_account_rest_together(self):
        names = self.use_three(1); self.app.service.save_settings({'flow_parallel_projects': 3})
        numbers = {'main': 0, 'back': 0, 'third': 2}
        def cycle(count):
            for _ in range(count):
                for name in names:
                    self.beat(name, account_index=numbers[name])
        cycle(3); self.assertEqual(['основной аккаунт', 'резервный аккаунт'], self.view()['same_account'])
        self.add(self.pids[0]); cycle(3)
        self.assertTrue(self.limit('main')['switched']); cycle(6)
        self.assertEqual({'third': self.pids[0]}, self.running())

    def test_account_list_is_validated(self):
        save = self.app.service.save_settings
        for wrong in (['https://example.com/project/x'], [BACKUP], [THIRD, THIRD], 'text', [THIRD] * 7):
            with self.assertRaises(DomainError):
                save({'flow_extra_project_urls': wrong})
        self.assertEqual([THIRD], save({'flow_extra_project_urls': ['', THIRD + ' ']})['flow_extra_project_urls'])
        for wrong in (0, 9, True, '2'):
            with self.assertRaises(DomainError):
                save({'flow_parallel_projects': wrong})
        save({'flow_parallel_projects': 8}); self.assertEqual(3, self.view()['parallel'])

    def portraits(self, name, pid, **changes):
        """A manual run in a chosen tab with this project open."""
        self.app.dispatch('POST', '/api/projects/current', {'project_id': pid})
        self.beat(name, claim_adapter=True, **changes); self.state[name].update(running=True, project=pid); self.beats(2)
        self.finish(name, frames=False); self.beats(3)

    def test_one_at_a_time_a_project_returns_to_the_tab_of_its_portraits(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        self.beats(); self.portraits('main', self.pids[0]); self.portraits('back', self.pids[1])
        for pid, name in ((self.pids[0], 'main'), (self.pids[1], 'back')):
            self.app.dispatch('POST', '/api/projects/current', {'project_id': pid}); self.beats(2)
            self.app.dispatch('POST', '/api/bridge/v1/command', {'action': 'start', 'project_id': pid}); self.beats(2)
            self.assertEqual({name: pid}, self.running())
            self.finish(name, frames=False); self.beats(3)

    def test_one_at_a_time_a_closed_tab_does_not_block_the_start(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        self.beats(); self.portraits('main', self.pids[0]); self.portraits('back', self.pids[1])
        self.app.dispatch('POST', '/api/projects/current', {'project_id': self.pids[0]})
        for _ in range(50):
            self.beat('back')
        self.app.dispatch('POST', '/api/bridge/v1/command', {'action': 'start', 'project_id': self.pids[0]}); self.beats(2, names=('back',))
        self.assertEqual({'back': self.pids[0]}, self.running())

    def test_side_by_side_each_project_returns_to_its_own_tab(self):
        self.beats(); self.portraits('back', self.pids[0]); self.portraits('main', self.pids[1])
        self.app.dispatch('POST', '/api/projects/current', {'project_id': self.pids[0]}); self.beats(2)
        self.app.dispatch('POST', '/api/bridge/v1/command', {'action': 'start', 'project_id': self.pids[0]}); self.beats(2)
        self.assertEqual({'back': self.pids[0]}, self.running())
        self.finish('back', frames=False); self.beats(3)
        self.add(self.pids[1], self.pids[2], self.pids[0]); self.beats(2)
        self.assertEqual({'main': self.pids[1], 'back': self.pids[2]}, self.running())  # The order of the queue wins.
        again = FlowQueue(self.app.service)
        self.assertEqual('main-flow', again.homes[self.pids[1]])

    def test_queue_starts_projects_in_their_own_tabs(self):
        self.beats(); self.portraits('back', self.pids[0]); self.portraits('main', self.pids[1])
        self.add(self.pids[0], self.pids[1]); self.beats(3)
        self.assertEqual({'back': self.pids[0], 'main': self.pids[1]}, self.running())

    def open_tabs(self, **data):
        return [row['role'] for row in self.app.dispatch('POST', '/api/flow-queue/open', data)['open']]

    def test_starting_the_queue_opens_only_the_missing_tabs(self):
        self.use_three(3); self.beats(names=('main',)); self.add(*self.pids)
        self.assertEqual({'backup', 'account3'}, set(self.open_tabs()))
        self.assertEqual([], self.open_tabs())  # Already on their way.
        self.assertTrue(self.view()['accounts'][1]['opening'])
        self.beats(names=('main', 'back', 'third')); self.assertEqual(3, len(self.running()))
        self.assertFalse(self.view()['accounts'][1]['opening'])
        # A tab that was closed again is opened at the user's next start, not by itself.
        for _ in range(65):
            self.assertNotIn('open_url', self.beat('main', can_open_tabs=True))
        self.assertEqual({'backup', 'account3'}, set(self.open_tabs()))

    def test_no_more_tabs_than_projects_and_the_allowed_number(self):
        self.use_three(3); self.beats(names=('main',)); self.add(*self.pids[:2])
        self.assertEqual(['backup'], self.open_tabs())
        self.app.service.save_settings({'flow_open_tabs': False}); self.now += 200; self.beats(names=('main',))
        self.assertEqual([], self.open_tabs())
        with self.assertRaises(DomainError):
            self.app.service.save_settings({'flow_open_tabs': 1})

    def test_finished_projects_open_nothing(self):
        self.use_three(3); self.done.update(self.pids[:3]); self.add(*self.pids[:3])
        self.assertEqual([], self.open_tabs())

    def test_one_project_at_a_time_needs_one_tab(self):
        self.app.service.save_settings({'flow_parallel_projects': 1}); self.add(*self.pids[:2])
        self.assertEqual(['primary'], self.open_tabs())
        self.now += 200; self.beats(names=('back',)); self.assertEqual([], self.open_tabs())

    def test_a_bridge_tab_opens_what_the_browser_blocked(self):
        self.use_three(3); self.beats(names=('main',)); self.add(*self.pids)
        roles = self.open_tabs(); self.assertNotIn('open_url', self.beat('main', can_open_tabs=True))
        self.app.dispatch('POST', '/api/flow-queue/open', {'failed': roles})
        self.assertEqual(BACKUP, self.beat('main', can_open_tabs=True)['open_url'])
        self.assertEqual(THIRD, self.beat('main', can_open_tabs=True)['open_url'])
        self.assertNotIn('open_url', self.beat('main', can_open_tabs=True))

    def test_a_spare_tab_is_opened_when_an_account_runs_out(self):
        self.use_three(2); self.beats(); self.add(*self.pids[:3])
        for _ in range(3):
            self.assertNotIn('open_url', self.beat('main', can_open_tabs=True)); self.assertNotIn('open_url', self.beat('back', can_open_tabs=True))
        self.now += 120; self.beats(3)
        self.assertTrue(self.limit('main')['switched']); self.now += 110
        urls = [self.beat(name, can_open_tabs=True).get('open_url') for _ in range(60) for name in ('back', 'main')]
        self.assertEqual([THIRD], [url for url in urls if url])  # Once, not at every report.

    def test_project_removed_while_its_tab_is_closed_frees_the_account(self):
        self.beats(); self.add(*self.pids[:2]); self.beats()
        lost = self.running()['back']; self.act('remove', lost)
        for _ in range(45):
            self.beat('main')
        self.reload('back'); self.add(self.pids[2]); self.beats(6, names=('main', 'back2'))
        self.assertEqual(self.pids[2], self.running().get('back2'))

    def test_frame_of_another_project_is_refused(self):
        scene = self.app.service.db.one('SELECT id FROM scenes WHERE project_id=?', (self.pids[0],))['id']
        with self.assertRaisesRegex(DomainError, 'другому проекту'):
            self.app.dispatch('POST', f'/api/scenes/{scene}/upload', {'project_id': self.pids[1], 'image': 'x'})

    def test_deleting_a_project_removes_it_from_the_queue(self):
        self.beats(); self.add(*self.pids[:3]); self.beats()
        from imagegen.project_maintenance import ProjectMaintenance
        ProjectMaintenance(self.app).delete_project(self.pids[0], {'confirm': True}); self.beats(6)
        self.assertEqual([None, 'running', 'running', None], self.states())

    def test_old_bridge_never_receives_queue_projects(self):
        self.beat('main', own_project=False); self.add(self.pids[0])
        for _ in range(4):
            self.beat('main', own_project=False)
        self.assertEqual('waiting', self.states()[0])
        self.assertTrue(self.view()['accounts'][0]['outdated'])


    def clips(self, name, pid, **changes):
        scenes = [row['id'] for row in self.app.service.db.all('SELECT id FROM scenes WHERE project_id=?', (pid,))]
        return scenes, self.limit(name, project_id=pid, kind='video', scene_ids=scenes, **changes)

    def test_clips_go_to_a_free_account_that_has_credits(self):
        for name in ('main', 'back'):
            self.beat(name, animations_only=True)
        self.state['main'].update(running=True, project=self.pids[3]); self.beat('main', animations_only=True)
        scenes, answer = self.clips('main', self.pids[3])
        self.assertTrue(answer['switched'])
        command = self.beat('back', animations_only=True)['command']
        self.assertEqual((command['project_id'], command['scene_ids'], command['animations_only']), (self.pids[3], scenes, True))
        self.assertEqual(self.running(), {'back': self.pids[3]})

    def test_clips_wait_for_a_busy_account_and_survive_a_restart(self):
        self.add(self.pids[0]); self.beat('back', animations_only=True); self.beat('back', animations_only=True)
        self.assertEqual(self.running(), {'back': self.pids[0]})
        self.state['main'].update(running=True, project=self.pids[3]); self.beat('main', animations_only=True)
        scenes, answer = self.clips('main', self.pids[3])
        self.assertTrue(answer['switched']); self.assertIn('освободившийся', answer['account'])
        self.assertEqual(FlowQueue(self.app.service).clips, {self.pids[3]: scenes})
        self.beat('back', animations_only=True); self.assertEqual(self.running(), {'back': self.pids[0]})
        self.done.add(self.pids[0]); self.state['back'].update(running=False)
        for _ in range(6):
            self.beat('back', animations_only=True)
        self.assertEqual(self.running(), {'back': self.pids[3]})
        self.assertEqual(self.app.flow_queue.clips, {})

    def test_a_new_start_skips_the_account_without_credits(self):
        self.app.service.save_settings({'flow_parallel_projects': 1})
        for name in ('main', 'back'):
            self.beat(name, animations_only=True)
        scenes, answer = self.clips('main', self.pids[3])
        self.assertTrue(answer['switched'])
        self.beat('back', animations_only=True); self.state['back'].update(running=False); self.beat('back', animations_only=True)
        lane = self.app.flow_bridge_v1
        self.beat('main', animations_only=True); lane.update(adapter_instance_id='main', flow_project_id='main-flow')
        start = {'action': 'start', 'project_id': self.pids[3], 'scene_ids': scenes, 'animations_only': True}
        with patch.dict(lane, animation_direction_contract='image-motion/3'):
            self.app.dispatch('POST', '/api/bridge/v1/command', start)
            self.assertEqual(lane['adapter_instance_id'], 'back')


if __name__ == '__main__':
    unittest.main()
