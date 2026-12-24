import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from imagegen.server import Application
from imagegen.service import Service, public_settings

KEYS = {'deepseek_api_key': 'sk-typed-by-hand', 'voicegen_api_key': 'voice-key', 'google_api_key': 'google-key', 'niche_api_key': 'tube-key'}


class SettingsStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.temporary.name)
        self.path = self.root / 'settings.json'
        environment = {key: value for key, value in os.environ.items() if key not in ('DEEPSEEK_API_KEY', 'VOICEGEN_API_KEY')}
        self.environment = patch.dict(os.environ, environment, clear=True)
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    @unittest.skipUnless(os.name == 'nt', 'Windows encryption')
    def test_keys_are_never_plain_in_the_file(self):
        service = Service(self.root)
        service.save_settings(dict(KEYS))
        text = self.path.read_text(encoding='utf-8')
        self.assertFalse([value for value in KEYS.values() if value in text])
        again = Service(self.root)
        self.assertEqual(KEYS, {key: again.settings()[key] for key in KEYS})
        again.set_niche_api_key('second')
        self.assertEqual({**KEYS, 'niche_api_key': 'second'}, {key: again.settings()[key] for key in KEYS})
        self.assertNotIn('dpapi:', json.dumps(public_settings(again.settings(), self.root)))

    @unittest.skipUnless(os.name == 'nt', 'Windows encryption')
    def test_file_of_an_older_version_is_encrypted_at_start_and_keeps_everything(self):
        self.path.write_text(json.dumps({**KEYS, 'flow_project_url': 'https://flow.google.com/project/a', 'ollama_url': 'x'}), encoding='utf-8-sig')
        service = Service(self.root)
        self.assertNotIn('sk-typed', self.path.read_text(encoding='utf-8'))
        self.assertEqual(KEYS, {key: service.settings()[key] for key in KEYS})
        self.assertEqual('https://flow.google.com/project/a', service.settings()['flow_project_url'])

    def test_key_from_the_environment_stays_there(self):
        os.environ['DEEPSEEK_API_KEY'] = 'old'
        self.path.write_text(json.dumps({'deepseek_api_key': 'old', 'flow_open_tabs': False}), encoding='utf-8')
        service = Service(self.root)
        service.save_settings({'flow_open_tabs': True})
        self.assertNotIn('deepseek_api_key', json.loads(self.path.read_text(encoding='utf-8')))
        os.environ['DEEPSEEK_API_KEY'] = 'new'
        self.assertEqual('new', service.settings()['deepseek_api_key'])
        service.save_settings({'deepseek_api_key': 'typed'})
        self.assertEqual('typed', Service(self.root).settings()['deepseek_api_key'])

    def test_damaged_file_is_put_aside_and_the_user_is_told(self):
        for damaged in ('{"a":', '', '[]', '\0' * 40):
            with self.subTest(damaged):
                self.path.write_text(damaged, encoding='utf-8')
                app = Application(self.root)
                shown = app.dispatch('GET', '/api/settings', None)
                self.assertIn('повреждён', shown['settings_problem'])
                self.assertEqual('flow', shown['image_backend'])
                self.assertFalse(self.path.exists())
                self.assertTrue(any(path.read_text(encoding='utf-8') == damaged for path in self.root.glob('settings.json.broken-*')))
                app.service.save_settings({'flow_open_tabs': False})
                self.assertEqual('', app.dispatch('GET', '/api/settings', None)['settings_problem'])

    def test_damage_while_running_does_not_lose_the_settings(self):
        service = Service(self.root)
        service.save_settings({'flow_video_concurrency': 2, 'deepseek_api_key': 'k'})
        self.path.write_text('{', encoding='utf-8')
        self.assertEqual((2, 'k'), (service.settings()['flow_video_concurrency'], service.settings()['deepseek_api_key']))
        service.save_settings({'flow_open_tabs': False})
        self.assertEqual((2, 'k'), (Service(self.root).settings()['flow_video_concurrency'], Service(self.root).settings()['deepseek_api_key']))

    @unittest.skipUnless(os.name == 'nt', 'Windows encryption')
    def test_key_of_another_computer_is_empty_but_not_destroyed(self):
        self.path.write_text(json.dumps({'deepseek_api_key': 'dpapi:AAAA', 'google_api_key': 'plain'}), encoding='utf-8')
        self.assertEqual('', Service(self.root).settings()['deepseek_api_key'])
        self.assertEqual('dpapi:AAAA', json.loads(self.path.read_text(encoding='utf-8'))['deepseek_api_key'])


if __name__ == '__main__':
    unittest.main()
