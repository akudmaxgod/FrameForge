import unittest
from unittest.mock import patch
from tests import test_veo_animation as fixtures
from imagegen.domain import DomainError

MAIN = 'https://flow.google.com/project/main-flow/tool/t1'
BACKUP = 'https://flow.google.com/u/1/project/backup-flow/tool/t2?mode=APP'


class FlowAccountsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.TestVeoAnimationPlan(); self.fixture.setUp(); self.addCleanup(self.fixture.tearDown)
        self.app = self.fixture.app; self.fixture.service = self.app.service
        self.pid = self.fixture._create_sample_project(3)
        self.app.dispatch('POST', '/api/projects/current', {'project_id': self.pid})
        self.app.service.save_settings({'flow_project_url': MAIN, 'flow_backup_project_url': BACKUP})
        self.now = 1000.0
        clock = patch('imagegen.server.time.time', side_effect=lambda: self.now); clock.start(); self.addCleanup(clock.stop)

    def beat(self, tab, flow, **changes):
        return self.app.dispatch('POST', '/api/bridge/v1/heartbeat', {
            'project_id': self.pid, 'flow_project_id': flow, 'adapter_instance_id': tab,
            'adapter_connected': True, 'scoped_scene_start': True, 'running': False, **changes})

    def ask(self, tab='main', flow='main-flow', kind='limit', **changes):
        return self.app.dispatch('POST', '/api/bridge/v1/failover', {
            'project_id': self.pid, 'flow_project_id': flow, 'adapter_instance_id': tab,
            'kind': kind, 'reason': 'лимит', **changes})

    def accounts(self):
        return {item['role']: item for item in self.app.dispatch('GET', '/api/bridge/v1/status', {})['accounts']}

    def test_the_open_backup_tab_receives_the_unfinished_queue(self):
        self.beat('main', 'main-flow', running=True); self.beat('spare', 'backup-flow')
        self.assertTrue(self.ask(scene_ids=['a', 'b'], images_only=True)['switched'])
        self.assertFalse(self.beat('main', 'main-flow')['owns_adapter'])
        answer = self.beat('spare', 'backup-flow')
        self.assertTrue(answer['owns_adapter'])
        self.assertEqual((answer['command']['action'], answer['command']['scene_ids'], answer['command']['images_only']), ('start', ['a', 'b'], True))
        self.assertIsNone(self.beat('spare', 'backup-flow', running=True, ack_command_id=answer['command']['id'])['command'])
        state = self.accounts()
        self.assertTrue(state['backup']['active']); self.assertGreater(state['primary']['resting_seconds'], 0)

    def test_a_single_project_travels_over_every_account(self):
        third = 'https://flow.google.com/u/2/project/third-flow/tool/t3'
        self.app.service.save_settings({'flow_extra_project_urls': [third]})
        self.beat('main', 'main-flow', running=True); self.beat('old', 'backup-flow'); self.now += 5
        self.beat('spare', 'backup-flow')
        self.assertTrue(self.ask()['switched'])
        answer = self.beat('spare', 'backup-flow')  # Not the older copy of that tab.
        self.beat('spare', 'backup-flow', running=True, ack_command_id=answer['command']['id'])
        self.assertEqual(third, self.ask('spare', 'backup-flow')['open_url'])
        self.beat('last', 'third-flow')
        self.assertEqual('аккаунт 3', self.ask('spare', 'backup-flow')['account'])
        answer = self.beat('last', 'third-flow')
        self.beat('last', 'third-flow', running=True, ack_command_id=answer['command']['id'])
        self.assertTrue(self.accounts()['account3']['active'])
        refused = self.ask('last', 'third-flow')
        self.assertFalse(refused['switched']); self.assertIn('Остальные аккаунты', refused['reason'])

    def test_a_closed_backup_tab_is_named_so_the_bridge_can_open_it(self):
        self.beat('main', 'main-flow', running=True)
        self.assertEqual(self.ask()['open_url'], BACKUP)
        self.assertTrue(self.beat('main', 'main-flow')['owns_adapter'])
        self.beat('spare', 'backup-flow')
        self.assertTrue(self.ask()['switched'])

    def test_two_exhausted_accounts_do_not_pass_the_queue_back_and_forth(self):
        self.beat('main', 'other-flow', running=True); self.beat('spare', 'backup-flow')
        self.assertTrue(self.ask(flow='other-flow')['switched'])
        command = self.beat('spare', 'backup-flow')['command']
        self.beat('spare', 'backup-flow', running=True, ack_command_id=command['id'])
        again = self.ask('spare', 'backup-flow')
        self.assertFalse(again['switched'])
        self.now += 3601
        self.beat('spare', 'backup-flow', running=True); self.beat('main', 'other-flow')
        self.assertTrue(self.ask('spare', 'backup-flow')['switched'])
        self.assertTrue(self.beat('main', 'other-flow')['owns_adapter'])

    def test_a_tab_that_never_answers_returns_the_queue(self):
        self.beat('main', 'main-flow', running=True); self.beat('spare', 'backup-flow')
        self.ask()
        self.now += 60; self.assertFalse(self.beat('main', 'main-flow')['owns_adapter'])
        self.now += 100; answer = self.beat('main', 'main-flow')
        self.assertTrue(answer['owns_adapter']); self.assertEqual(answer['command']['action'], 'start')

    def test_it_stays_put_when_switching_is_off_or_google_asks_for_a_check(self):
        self.beat('main', 'main-flow', provider_hold=True); self.beat('spare', 'backup-flow')
        self.assertFalse(self.ask()['switched'])
        self.beat('main', 'main-flow'); self.app.service.save_settings({'flow_auto_switch': False})
        self.assertFalse(self.ask()['switched'])
        self.app.service.save_settings({'flow_auto_switch': True})
        self.assertFalse(self.ask('stranger')['switched'])
        with self.assertRaises(DomainError): self.ask(kind='captcha')

    def test_an_idle_backup_tab_does_not_take_the_queue_from_the_main_one(self):
        self.assertFalse(self.beat('spare', 'backup-flow')['owns_adapter'])
        self.assertTrue(self.beat('main', 'main-flow')['owns_adapter'])
        self.now += 95; self.beat('main', 'main-flow')
        self.now += 95; self.assertFalse(self.beat('spare', 'backup-flow')['owns_adapter'])

    def test_a_second_google_account_keeps_its_number_in_the_address(self):
        self.app.dispatch('POST', '/api/bridge/v1/discover-tool', {'path': '/u/1/project/backup-flow/tool/t2'})
        self.assertIsNone(self.app.dispatch('GET', '/api/flow-link', {})['candidate'])
        self.app.dispatch('POST', '/api/bridge/v1/discover-tool', {'path': '/u/2/project/third/tool/t3'})
        self.assertEqual(self.app.dispatch('GET', '/api/flow-link', {})['candidate'], 'https://flow.google.com/u/2/project/third/tool/t3')


    def test_spent_video_credits_move_only_the_clips(self):
        scenes = [row['id'] for row in self.app.service.db.all('SELECT id FROM scenes LIMIT 2')]
        self.beat('main', 'main-flow', running=True, animations_only=True); self.beat('spare', 'backup-flow', animations_only=True)
        with self.assertRaises(DomainError): self.ask(kind='video')
        self.assertTrue(self.ask(kind='video', scene_ids=scenes)['switched'])
        command = self.beat('spare', 'backup-flow', animations_only=True)['command']
        self.assertEqual((command['animations_only'], command['images_only'], command['scene_ids']), (True, False, scenes))
        account = self.app.dispatch('GET', '/api/bridge/v1/status', None)['accounts'][0]
        # The first account can still draw pictures.
        self.assertGreater(account['video_resting_seconds'], 0); self.assertEqual(account['resting_seconds'], 0)
        self.beat('spare', 'backup-flow', running=True, ack_command_id=command['id'], animations_only=True)
        self.beat('main', 'main-flow', animations_only=True)
        answer = self.ask('spare', flow_project_id='backup-flow', kind='video', scene_ids=scenes)
        self.assertFalse(answer['switched']); self.assertIn('Кредиты на видео', answer['reason'])


    def test_a_new_copy_of_the_tool_replaces_the_old_address(self):
        found = lambda path, **more: self.app.dispatch('POST', '/api/bridge/v1/discover-tool', {'path': path, **more})
        # The same Flow project: only the newer tool takes the address over.
        found('/u/1/project/backup-flow/tool/old-one')
        self.assertEqual(self.app.service.settings()['flow_backup_project_url'], BACKUP)
        found('/u/1/project/backup-flow/tool/new-one', video_pool=True)
        self.assertEqual(self.app.service.settings()['flow_backup_project_url'], 'https://flow.google.com/u/1/project/backup-flow/tool/new-one')
        # Another project of the same Google account, added with its number button.
        third, fresh = 'https://flow.google.com/u/2/project/third/tool/t3', 'https://flow.google.com/u/2/project/third-b/tool/t9'
        self.app.service.save_settings({'flow_extra_project_urls': [third]})
        found('/u/2/project/third-b/tool/t9', video_pool=True)
        state = self.app.dispatch('POST', '/api/flow-link', {'role': 'renew', 'url': fresh})
        self.assertEqual((state['backup'].split('/tool')[0], state['extra']), ('https://flow.google.com/u/1/project/backup-flow', [fresh]))


if __name__ == '__main__':
    unittest.main()
