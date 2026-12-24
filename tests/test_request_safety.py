"""Another site must not be able to command the local server, and deletion must be all or nothing."""
import socket
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from imagegen.project_maintenance import ProjectMaintenance
from imagegen.server import Application, make_server


class RequestSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.app = Application(self.temporary.name)
        self.server = make_server(self.app, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.project = self.app.service.create_project({'title': 'x', 'story': 'Жил старик у моря.'})['id']

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.temporary.cleanup()

    def send(self, raw):
        """Everything the server answers on one connection until it closes or falls silent."""
        with socket.create_connection(('127.0.0.1', self.server.server_port)) as connection:
            connection.settimeout(1.5)
            connection.sendall(raw)
            answer = b''
            try:
                while block := connection.recv(65536):
                    answer += block
                return answer, True
            except socket.timeout:
                return answer, False

    def request(self, line, body=b'', **headers):
        lines = [line + ' HTTP/1.1', 'Host: 127.0.0.1', *(f"{key.replace('_', '-')}: {value}" for key, value in headers.items())]
        if body:
            lines.append(f'Content-Length: {len(body)}')
        return '\r\n'.join(lines).encode() + b'\r\n\r\n' + body

    def projects(self):
        return self.app.service.db.one('SELECT COUNT(*) AS n FROM projects')['n']

    def hidden(self):
        return self.request('DELETE /api/maintenance/projects/delete-all', X_Session_Token=self.app.token)

    def test_command_hidden_in_a_refused_body_is_not_executed(self):
        # The hidden command even carries the right token: the connection itself must be closed.
        for line, headers in (('POST /api/x', {'Origin': 'https://evil.example'}), ('POST /api/settings', {'X_Session_Token': 'old'}),
                              ('GET /api/version', {}), ('DELETE /api/x', {}), ('OPTIONS /api/x', {}),
                              ('POST /api/finished-video', {'X_Session_Token': self.app.token})):
            with self.subTest(line):
                answer, closed = self.send(self.request(line, self.hidden(), **headers))
                self.assertEqual(1, answer.count(b'HTTP/1.1 '))
                self.assertIn(b'Connection: close', answer)
                self.assertTrue(closed)
                self.assertEqual(1, self.projects())

    def test_unclear_body_length_is_refused(self):
        for headers in ('Transfer-Encoding: chunked', 'Content-Length: 0\r\nContent-Length: 9', 'Content-Length: +5', 'Content-Length: x'):
            with self.subTest(headers):
                answer, closed = self.send(f'POST /api/x HTTP/1.1\r\nHost: 127.0.0.1\r\n{headers}\r\n\r\n'.encode() + self.hidden())
                self.assertTrue(answer.startswith(b'HTTP/1.1 400'))
                self.assertTrue(closed)
                self.assertEqual(1, self.projects())

    def test_large_refused_body_still_shows_the_answer(self):
        answer, closed = self.send(self.request('POST /api/x', b'x' * 600_000, Origin='https://evil.example'))
        self.assertTrue(answer.startswith(b'HTTP/1.1 403'))
        self.assertTrue(closed)

    def test_connection_is_kept_after_ordinary_requests(self):
        beat = self.request('POST /api/bridge/v1/beat', b'{}', X_Client='google-flow')
        answer, closed = self.send(beat + self.request('OPTIONS /api/x') + self.request('GET /api/version'))
        self.assertEqual(3, answer.count(b'HTTP/1.1 '))
        self.assertFalse(closed)

    def test_calling_itself_the_bridge_does_not_replace_the_token(self):
        delete = f'/api/maintenance/projects/{self.project}/delete'
        for line in (f'POST {delete}', f'DELETE {delete}', 'DELETE /api/maintenance/projects/delete-all', 'POST /api/settings'):
            with self.subTest(line):
                answer, _ = self.send(self.request(line, b'{"confirm":true}', X_Client='google-flow'))
                self.assertTrue(answer.startswith(b'HTTP/1.1 403'))
                self.assertEqual(1, self.projects())
        for path in ('/api/bridge/v1/heartbeat', '/api/scenes/none/upload', '/api/scenes/none/animation/progress',
                     '/api/characters/none/cast-start', f'/api/projects/{self.project}/animation/prepare-direction'):
            with self.subTest(path):
                answer, _ = self.send(self.request('POST ' + path, b'{}', X_Client='google-flow'))
                self.assertFalse(answer.startswith(b'HTTP/1.1 403'), answer[:300])


class ProjectDeletionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.temporary.name).resolve()
        self.app = Application(self.root)
        self.db = self.app.service.db
        self.first, self.second = (self.app.service.create_project({'title': title, 'story': 'Жил старик у моря.'})['id'] for title in 'ab')

    def tearDown(self):
        self.temporary.cleanup()

    def file(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'12345')
        return path

    def media(self, item, project, relative):
        with self.db.transaction() as connection:
            connection.execute('''INSERT INTO media_library_items(id,project_id,file_path,original_name,media_type,sha256,size_bytes,created_at,updated_at)
                VALUES(?,?,?,'clip','image','s',5,'t','t')''', (item, project, relative))
        return self.file(relative)

    def test_everything_of_the_project_goes_and_nothing_else(self):
        first, second = self.first, self.second
        own = [self.media('m1', first, f'outputs/media_library/{first}/one.png'), self.file(f'outputs/media_library/{first}/thumbs/one.jpg'),
               self.file(f'projects/{first}/images/a.png'), self.file(f'assets/{first}/voice.mp3'), self.file(f'voice/{first}/plan.json')]
        shared = self.file(f'outputs/media_library/{first}/shared.png')
        self.media('m2', second, f'outputs/media_library/{first}/shared.png')
        other = self.media('m3', second, f'outputs/media_library/{second}/two.png')
        with self.db.transaction() as connection:
            connection.execute("INSERT INTO material_search_plans(id,project_id,created_at,updated_at) VALUES('p1',?,'t','t')", (first,))
        result = ProjectMaintenance(self.app).delete_project(first)
        self.assertEqual((5, 25, 0), (result['deleted_files'], result['freed_bytes'], result['failed_files']))
        self.assertFalse([path for path in own if path.exists()])
        self.assertTrue(shared.exists() and other.exists())
        self.assertFalse((self.root / 'projects' / first).exists())
        connection = sqlite3.connect(self.root / 'app.sqlite')
        try:
            for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                if any(column[1] == 'project_id' for column in connection.execute(f'PRAGMA table_info({table})')):
                    self.assertEqual(0, connection.execute(f'SELECT COUNT(*) FROM {table} WHERE project_id=?', (first,)).fetchone()[0], table)
            self.assertEqual(2, connection.execute('SELECT COUNT(*) FROM media_library_items').fetchone()[0])
            self.assertEqual([(second,)], connection.execute('SELECT id FROM projects').fetchall())
        finally:
            connection.close()

    def test_failed_deletion_keeps_the_pictures(self):
        picture = self.file(f'projects/{self.first}/images/a.png')
        with self.db.transaction() as connection:
            connection.execute("CREATE TRIGGER refuse BEFORE DELETE ON projects BEGIN SELECT RAISE(ABORT,'busy'); END")
        with self.assertRaises(sqlite3.Error):
            ProjectMaintenance(self.app).delete_project(self.first)
        self.assertTrue(picture.exists())
        self.assertEqual(2, self.db.one('SELECT COUNT(*) AS n FROM projects')['n'])


if __name__ == '__main__':
    unittest.main()
