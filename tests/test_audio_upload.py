from base64 import b64encode
import hashlib
from http.client import HTTPConnection
import io
import json
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote
import unittest
import wave

from imagegen.editing import MAX_AUDIO_UPLOAD_BYTES, av
from imagegen.server import Application, make_server


def sample_audio():
    data = io.BytesIO()
    with wave.open(data, 'wb') as audio:
        audio.setparams((1, 2, 8_000, 0, 'NONE', 'not compressed'))
        audio.writeframes(b'\0\0' * 8_000)
    return data.getvalue()


@unittest.skipIf(av is None, 'PyAV unavailable')
class AudioUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Application(self.temp.name)
        self.pid = self.app.service.create_project({'title': 'Audio upload', 'story': 'Sample story.'})['id']
        self.server = make_server(self.app, port=0)
        worker = Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, body, *, length=None, session=True, content_type='application/octet-stream'):
        headers = {'Content-Type': content_type, 'Connection': 'close',
                   'X-File-Name': quote('озвучка.wav'),
                   'Content-Length': str(len(body) if length is None else length)}
        if session:
            headers['X-Session-Token'] = self.app.token
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            connection.request('POST', f'/api/projects/{self.pid}/edit/audio', body, headers)
            if length is not None and length > len(body) and length <= MAX_AUDIO_UPLOAD_BYTES:
                import socket
                connection.sock.shutdown(socket.SHUT_WR)
            response = connection.getresponse()
            return response.status, json.load(response)
        finally:
            connection.close()

    def assert_upload_directory_empty(self):
        directory = self.app.service.root / 'edit_uploads'
        self.assertFalse(list(directory.glob('*')))

    def test_binary_and_legacy_requests_create_equivalent_asset(self):
        audio = sample_audio()
        raw_status, raw = self.request(audio)
        legacy_status, legacy = self.request(
            json.dumps({'filename': 'voice.wav', 'data': b64encode(audio).decode()}).encode(),
            content_type='application/json',
        )
        self.assertEqual((raw_status, legacy_status), (200, 200))
        for uploaded in (raw, legacy):
            self.assertAlmostEqual(uploaded['duration_ms'], 1_000)
            asset = self.app.service.asset(uploaded['asset_id'])
            self.assertEqual(asset['project_id'], self.pid)
            self.assertEqual(asset['sha256'], hashlib.sha256(audio).hexdigest())
            self.assertEqual((self.app.service.root / asset['path']).read_bytes(), audio)
        self.assert_upload_directory_empty()

    def test_limits_session_and_bad_uploads_leave_no_asset(self):
        self.assertEqual(self.request(b'', length=MAX_AUDIO_UPLOAD_BYTES + 1)[0], 413)
        self.assertEqual(self.request(b'')[0], 413)
        self.assertEqual(self.request(b'', session=False)[0], 403)
        self.assertEqual(self.request(b'broken')[0], 400)
        self.assertEqual(self.request(b'incomplete', length=100)[0], 400)
        self.assertFalse(self.app.service.db.all('SELECT id FROM assets WHERE project_id=?', (self.pid,)))
        self.assert_upload_directory_empty()
