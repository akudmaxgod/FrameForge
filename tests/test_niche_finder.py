import io
import json
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from openpyxl import load_workbook

from imagegen.niche_finder.jobs import NicheJobs
from imagegen.niche_finder.languages import LANGUAGES, RUSSIAN
from imagegen.niche_finder.youtube import Video
from imagegen.server import Application, make_server


class NicheFinderTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.app = Application(temporary.name)
        judge = patch('imagegen.niche_finder.jobs.make_judge', return_value=None)  # never call paid AI from tests
        judge.start()
        self.addCleanup(judge.stop)
        self.server = make_server(self.app, port=8766)
        self.addCleanup(self.server.server_close)
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.wait_for_worker)

    def wait_for_worker(self):
        deadline = time.monotonic() + 3
        while self.app.niche_jobs.active and time.monotonic() < deadline:
            time.sleep(.01)

    def request(self, path, payload=None, authenticated=True, binary=False):
        headers = {'Content-Type': 'application/json'} if payload is not None else {}
        if authenticated:
            headers['X-Session-Token'] = self.app.token
        request = Request(self.base + '/api' + path,
                          data=json.dumps(payload).encode() if payload is not None else None,
                          headers=headers)
        with urlopen(request, timeout=3) as response:
            body = response.read()
        return body if binary else json.loads(body)

    def wait_for(self, job_path, expected):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = self.request(job_path)
            if result['state'] in expected:
                return result
            time.sleep(.02)
        self.fail('Unexpected job state: ' + result['state'])

    def test_background_search_export_and_settings_redaction(self):
        self.assertFalse(self.request('/niches/settings')['niche_key_configured'])
        marker = uuid4().hex
        for value in (marker, ''):
            response = self.request('/settings', {'niche_api_key': value})
            self.assertNotIn(marker, json.dumps(response))
        self.assertEqual(self.request('/niches/settings'), {'niche_key_configured': True, 'key_suffix': marker[-4:]})
        self.assertNotIn(marker, json.dumps(self.request('/settings')))
        calls = []

        def fake_api(api, channels, workers, pages):
            calls.append(api.key == marker)
            channels[0].data_source = 'api'

        video = Video('dQw4w9WgXcQ', 'История 1+1', 1500, 1200, 'test-channel', 'Канал', '=1+1')

        with patch('imagegen.niche_finder.niche_finder.search', return_value=[video]), \
             patch('imagegen.niche_finder.niche_finder.YouTubeAPI.check'), \
             patch('imagegen.niche_finder.niche_finder.api_enrich_all', side_effect=fake_api):
            submitted = self.request('/niches/search', {'keywords': [' =1+1 ', '=1+1'], 'expand': 0})
            job_path = '/niches/jobs/' + submitted['job_id']
            result = self.wait_for(job_path, {'done', 'error'})
        self.assertEqual(result['state'], 'done')
        self.assertEqual(calls, [True])
        self.assertEqual(result['keywords'], ['=1+1'])
        self.assertNotIn(marker, json.dumps(result))
        book = load_workbook(io.BytesIO(self.request(job_path + '/export.xlsx', binary=True)))
        self.addCleanup(book.close)
        cell = book['Ниши']['A2']
        self.assertEqual((cell.value, cell.data_type), ('=1+1', 's'))
        history = self.request('/niches/history')['jobs']
        self.assertEqual(history[0]['id'], submitted['job_id'])
        restarted = NicheJobs(self.app.service)
        self.assertEqual(restarted.status(submitted['job_id'])['results'], result['results'])

    def test_write_token_validation_and_cancellation(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def blocked_runner(words, options, key, progress, check):
            entered.set()
            release.wait(3)
            check()
            return []

        self.app.niche_jobs.runner = blocked_runner
        with self.assertRaises(HTTPError) as denied:
            self.request('/niches/search', {'keywords': ['test']}, authenticated=False)
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(HTTPError) as invalid:
            self.request('/niches/search', {'keywords': [' ']})
        self.assertEqual(invalid.exception.code, 400)
        submitted = self.request('/niches/search', {'keywords': ['test']})
        self.assertTrue(entered.wait(3))
        job_path = '/niches/jobs/' + submitted['job_id']
        with self.assertRaises(HTTPError) as duplicate:
            self.request('/niches/search', {'keywords': ['another']})
        self.assertEqual(duplicate.exception.code, 409)
        self.assertEqual(self.request(job_path + '/cancel', {})['state'], 'cancelling')
        release.set()
        self.assertEqual(self.wait_for(job_path, {'cancelled', 'error'})['state'], 'cancelled')
        with self.assertRaises(HTTPError) as missing:
            self.request('/niches/preview/invalid')
        self.assertEqual(missing.exception.code, 400)


    def test_suggestions_and_key_management(self):
        hints = [('архитектура архитектуры', 40), ('советская архитектура', 18), ('архитектура в советская', 12),
                 ('архитектура 90 х', 10), ('кто построил колизей', 10)]
        with patch('imagegen.niche_finder.jobs.suggest_queries', return_value=hints) as suggest:
            reply = self.request('/niches/suggest', {'seed': ' архитектура '})
            self.assertEqual([(item['query'], item['group']) for item in reply['suggestions']], [
                ('советская архитектура', 'top'), ('архитектура 90 х', 'more'), ('кто построил колизей', 'near')])
            suggest.assert_called_once_with('архитектура', language=RUSSIAN)
        marker = uuid4().hex
        with patch('imagegen.niche_finder.jobs.YouTubeAPI') as client:
            verified = self.request('/niches/settings/check', {'key': marker})
            self.assertIs(verified['verified'], True)
            self.assertTrue(client.call_args.args[0] == marker)
            client.return_value.check.assert_called_once_with()
            client.return_value.check.side_effect = RuntimeError(marker)
            rejected = self.request('/niches/settings/check', {'key': marker})
            self.assertIs(rejected['verified'], False)
            self.assertNotIn(marker, json.dumps(rejected))
        self.assertNotIn(marker, json.dumps(verified))
        self.assertEqual(verified['key_suffix'], marker[-4:])
        self.assertNotIn(marker, json.dumps(self.request('/settings')))
        with self.assertRaises(HTTPError) as denied:
            self.request('/niches/settings/remove', {}, authenticated=False)
        self.assertEqual(denied.exception.code, 403)
        self.assertFalse(self.request('/niches/settings/remove', {})['niche_key_configured'])
        self.assertFalse(self.request('/settings')['niche_key_configured'])

    def test_default_search_repeat_and_activity(self):
        calls = []

        def fake(words, options, key, progress, check):
            calls.append((words, options))
            progress(44, 'Поиск выполнен', search=(len(words), len(words)))
            progress(90, 'Каналы обработаны', channels=(3, 3))
            return [('Ниши', []), ('Все каналы', [])]

        self.app.niche_jobs.runner = fake
        first = self.request('/niches/search', {'keywords': [], 'period': 'week', 'per_query': 120})['job_id']
        first_path = '/niches/jobs/' + first
        saved = self.wait_for(first_path, {'done', 'error'})
        self.assertEqual(saved['state'], 'done')
        self.assertEqual(saved['keywords'], list(RUSSIAN.seeds))
        self.assertEqual(saved['activity']['steps']['channels'], [3, 3])
        self.assertTrue(saved['activity']['log'])
        self.request(first_path + '/clear-log', {})
        self.assertEqual(self.request(first_path)['activity']['log'], [])
        self.wait_for_worker()
        repeated = self.request(first_path + '/repeat', {})['job_id']
        self.assertNotEqual(repeated, first)
        self.assertEqual(self.wait_for('/niches/jobs/' + repeated, {'done', 'error'})['state'], 'done')
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(self.request('/niches/history')['jobs'][0]['id'], repeated)
        with patch('imagegen.niche_finder.jobs.os.startfile') as startfile:
            self.assertEqual(self.request(first_path + '/open-folder', {}), {'opened': True})
            startfile.assert_called_once_with(str(self.app.niche_jobs.root / first))
            with self.assertRaises(HTTPError) as denied:
                self.request(first_path + '/open-folder', {}, authenticated=False)
            self.assertEqual(denied.exception.code, 403)
