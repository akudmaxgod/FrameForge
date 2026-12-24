import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from imagegen.server import Application, make_server
from imagegen.service import Service, public_settings
from imagegen.voice_generation import VoiceGeneration
from imagegen.voicegen import VoiceGenClient, VoiceGenError, _SafeRedirect
from tests.test_montage import wav


class FakeHTTP:
    def __init__(self):
        self.requests = []
        self.fail = None

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        if self.fail:
            raise HTTPError(request.full_url, self.fail, 'test', {}, io.BytesIO(b'{}'))
        return io.BytesIO(b'{}')


class ClientTests(unittest.TestCase):
    def test_paths_headers_and_timeouts(self):
        transport = FakeHTTP()
        client = VoiceGenClient('voicegen-test-key', opener=transport)
        client.me()
        client.voices('cartesia', 'Иван', 'shared', 2)
        client.set_favorite('one/two', True)
        client.download('42')
        client.download_url('https://cdn.example.test/voice.srt')
        calls = transport.requests
        self.assertEqual(calls[0][0].full_url, 'https://api.qw1voicegencore.pro/api/v1/client/me')
        self.assertIn('category=shared', calls[1][0].full_url)
        self.assertIn('one%2Ftwo/favorite', calls[2][0].full_url)
        self.assertEqual(calls[2][0].method, 'PUT')
        self.assertEqual(calls[0][0].get_header('Authorization'), 'Bearer voicegen-test-key')
        self.assertEqual([call[1] for call in calls], [30,30,30,300,300])
        self.assertIsNone(calls[4][0].get_header('Authorization'))

    def test_error_translation_and_redaction(self):
        fake = FakeHTTP()
        client = VoiceGenClient('voicegen-test-key', opener=fake)
        for code, message in [(401, 'Неверный ключ'), (403, 'Нет активного пакета'), (503, 'временно недоступен')]:
            fake.fail = code
            with self.assertRaisesRegex(VoiceGenError, message) as captured:
                client.me()
            self.assertNotIn('voicegen-test-key', str(captured.exception))
        self.assertEqual(client.safe_text('key=voicegen-test-key', ''), 'key=[скрыто]')

    def test_redirect_header_is_removed_only_for_other_origin(self):
        req = Request('https://api.qw1voicegencore.pro/api', headers={'Authorization': 'Bearer voicegen-test-key'})
        handler = _SafeRedirect()
        same = handler.redirect_request(req, None, 302, 'test', {}, 'https://api.qw1voicegencore.pro/audio')
        other = handler.redirect_request(req, None, 302, 'test', {}, 'https://files.example.test/audio')
        self.assertTrue(same.get_header('Authorization'))
        self.assertIsNone(other.get_header('Authorization'))


class FakeClient(VoiceGenClient):
    def __init__(self):
        super().__init__('voicegen-test-key')
        self.submissions = []
        self.tasks = []
        self.reading = threading.Event()
        self.fail_once = False
        self.error = False
        self.hold = None

    def create_task(self, payload):
        self.submissions.append(payload.copy())
        if self.fail_once:
            self.fail_once = False
            raise VoiceGenError('Связь прервалась.', retryable=True)
        return {'task': {'id': 'remote-1'}}

    def task(self, task_id):
        self.tasks.append(task_id)
        self.reading.set()
        if self.hold is not None:
            self.hold.wait(4)
        if self.error:
            return {'task': {'status': 'error', 'error_message': 'Ошибка voicegen-test-key'}}
        return {'task': {'status': 'done', 'timestamps_complete': True, 'timestamps_url': '/mock.srt'}}

    def download(self, task_id):
        return wav()

    def download_url(self, url):
        return b'1\n00:00:00,000 --> 00:00:01,000\nSample\n'


class JobTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(ignore_cleanup_errors=True)  # a worker may still hold the base
        self.addCleanup(self.directory.cleanup)
        env = patch.dict(os.environ, {'VOICEGEN_API_KEY': 'voicegen-test-key'})
        env.start()
        self.addCleanup(env.stop)
        self.service = Service(self.directory.name)
        self.project = self.service.create_project({'title': 'Озвучка', 'story': 'Путник входит в город.'})['id']
        self.client = FakeClient()
        self.jobs = VoiceGeneration(self.service, lambda _: self.client, wait=lambda _: None)

    def wait_for(self, job_id, expected):
        until = time.monotonic()+7
        while time.monotonic() < until:
            result = self.jobs.job(self.project, job_id)
            if result['state'] in ('done', 'error', 'cancelled'):
                self.assertEqual(result['state'], expected, result['error'])
                return result
            time.sleep(.02)
        self.fail('Задача не завершилась')

    def start(self):
        return self.jobs.start(self.project, 'Говорит герой.', {'voice_id':'voice-1','voice_source':'cartesia',
                               'voice_name':'Голос 1','speed':120,'settings_preset':'expressive'})

    def test_retry_keeps_uuid_and_persists_files(self):
        self.client.fail_once = True
        self.client.hold = threading.Event()
        job = self.start()
        self.assertTrue(self.client.reading.wait(3))
        self.assertEqual(self.jobs.job(self.project, job['id'])['state'], 'running')
        self.client.hold.set()
        done = self.wait_for(job['id'], 'done')
        left, right = self.client.submissions
        self.assertEqual(left, right)
        self.assertEqual(left['client_task_id'], self.jobs._get(job['id'])['client_task_id'])
        self.assertEqual(left['timestamps_granularity'], 'phrase')
        self.assertTrue(left['include_timestamps'])
        self.assertNotIn('voice_engine_settings', left)
        asset = self.service.db.one('SELECT path FROM assets WHERE id=?', (done['asset_id'],))
        self.assertTrue((self.service.root / asset['path']).is_file())
        self.assertIn(b'Sample', self.jobs.subtitles(self.project, done['asset_id']))

    def test_explicit_retry_reuses_id_after_all_transport_retries(self):
        submit = self.client.create_task
        def interrupted(payload):
            self.client.submissions.append(payload.copy())
            raise VoiceGenError('Связь прервалась.', retryable=True)
        self.client.create_task = interrupted
        job = self.start()
        self.wait_for(job['id'], 'error')
        deadline = time.monotonic()+2
        while job['id'] in self.jobs.workers and time.monotonic()<deadline:
            time.sleep(.01)
        self.client.create_task = submit
        retried = self.start()
        self.assertEqual(retried['id'], job['id'])
        self.wait_for(job['id'], 'done')
        self.assertEqual(len(self.client.submissions), 4)
        self.assertEqual(len({item['client_task_id'] for item in self.client.submissions}), 1)

    def test_cancel_queued_job_before_provider_request(self):
        original = self.jobs._launch
        self.jobs._launch = lambda job: None
        job = self.start()
        self.jobs._launch = original
        self.jobs.cancel(self.project, job['id'])
        self.wait_for(job['id'], 'cancelled')
        self.assertEqual(self.client.submissions, [])

    def test_remote_error_is_redacted(self):
        self.client.error = True
        done = self.wait_for(self.start()['id'], 'error')
        self.assertEqual(done['error'], 'Ошибка [скрыто]')

    def test_restart_polls_existing_remote_task(self):
        original = self.jobs._launch
        self.jobs._launch = lambda job: None
        job = self.start()
        self.assertEqual(job['state'], 'queued')
        self.jobs._update(job['id'], 'running', remote='existing-remote')
        self.jobs._launch = original
        self.jobs.resume()
        self.wait_for(job['id'], 'done')
        self.assertEqual(self.client.submissions, [])
        self.assertEqual(self.client.tasks, ['existing-remote'])

    def test_restart_after_ambiguous_submission_reuses_uuid(self):
        self.jobs._launch = lambda job: None
        job = self.start()
        self.jobs._update(job['id'], 'running')
        expected = self.jobs._get(job['id'])['client_task_id']
        self.jobs = VoiceGeneration(self.service, lambda _: self.client, wait=lambda _: None)
        self.jobs.resume()
        self.wait_for(job['id'], 'done')
        self.assertEqual(self.client.submissions[0]['client_task_id'], expected)

    def test_settings_key_is_redacted_and_empty_save_preserves_it(self):
        self.assertTrue(public_settings(self.service.settings())['voicegen_key_configured'])
        self.service.save_settings({'voicegen_api_key': 'stored-test-key'})
        self.service.save_settings({'voicegen_api_key': ''})
        self.assertEqual(self.service.settings()['voicegen_api_key'], 'stored-test-key')
        self.assertEqual(public_settings(self.service.settings())['voicegen_api_key'], '')
        self.assertNotIn('voicegen_api_key', self.service.profile())

    def test_project_http_routes_use_existing_audio(self):
        path = Path(self.directory.name) / 'speech.upload'
        path.write_bytes(wav())
        asset = self.service.editing.import_audio_file(self.project, path, 'my-voice.wav')
        app = Application(self.directory.name)
        server = make_server(app, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        root = f'http://127.0.0.1:{server.server_port}/api/projects/{self.project}/voice'
        with urlopen(root, timeout=5) as response:
            detail = json.load(response)
        self.assertEqual(detail['text'], 'Путник входит в город.')
        self.assertEqual(detail['tracks'][0]['name'], 'my-voice.wav')
        request = Request(root+'/select', json.dumps({'asset_id':asset['asset_id']}).encode(),
                          headers={'X-Session-Token': app.token, 'Content-Type': 'application/json'})
        with urlopen(request, timeout=5) as response:
            self.assertEqual(json.load(response)['asset_id'], asset['asset_id'])
        with urlopen(root, timeout=5) as response:
            self.assertEqual(json.load(response)['selected_asset_id'], asset['asset_id'])


class CloneTests(unittest.TestCase):
    def test_clone_request_is_multipart_with_name(self):
        transport = FakeHTTP()
        client = VoiceGenClient('voicegen-test-key', opener=transport)
        client.clone(b'AUDIO', 'мой голос.mp3', 'Диктор')
        client.clone_job('7')
        request = transport.requests[0][0]
        self.assertTrue(request.full_url.endswith('/api/v1/client/voice-jobs/clone'))
        self.assertIn('multipart/form-data; boundary=', request.get_header('Content-type'))
        self.assertIn(b'name="audio_file"', request.data)
        self.assertIn(b'AUDIO', request.data)
        self.assertIn('name="voice_name"'.encode(), request.data)
        self.assertTrue(transport.requests[1][0].full_url.endswith('/voice-jobs/7'))

    def test_service_checks_length_and_reads_voice_id(self):
        import base64
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'VOICEGEN_API_KEY': 'voicegen-test-key'}):
            service = Service(directory)
            sent = []

            class Clone:
                def clone(self, audio, filename, name):
                    sent.append((filename, name))
                    return {'job': {'id': 'j1', 'status': 'queued'}}

                def clone_job(self, job_id):
                    return {'job': {'id': job_id, 'status': 'done', 'result': {'voice_id': 'clone-9'}}}

            jobs = VoiceGeneration(service, lambda _: Clone(), wait=lambda _: None)
            short = base64.b64encode(wav()).decode()  # test wav is shorter than 3 s
            with self.assertRaisesRegex(Exception, 'от 3 до 60'):
                jobs.clone({'filename': 'a.wav', 'audio_b64': short})
            with self.assertRaisesRegex(Exception, 'MP3 или WAV'):
                jobs.clone({'filename': 'a.ogg', 'audio_b64': short})
            self.assertEqual(sent, [])
            self.assertEqual(jobs.clone_status('j1')['voice_id'], 'clone-9')
