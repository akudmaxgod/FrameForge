import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from imagegen.db import Database
from imagegen.domain import story_segments


class SharedReads(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 'app.sqlite')

    def tearDown(self):
        self.temp.cleanup()

    def test_one_connection_serves_the_whole_block_and_nested_blocks(self):
        with patch.object(self.db, 'connect', wraps=self.db.connect) as connect:
            with self.db.shared_reads():
                with self.db.shared_reads():
                    self.db.one('SELECT 1 AS n')
                self.assertEqual(self.db.one('SELECT 2 AS n')['n'], 2)
            self.assertEqual(connect.call_count, 1)
            self.db.one('SELECT 3 AS n')
            self.assertEqual(connect.call_count, 2)

    def test_block_sees_writes_committed_meanwhile(self):
        count = lambda: self.db.one('SELECT COUNT(*) AS n FROM events')['n']
        with self.db.shared_reads():
            before = count()
            with self.db.transaction() as connection:
                connection.execute("INSERT INTO events(project_id,kind,data,created_at) VALUES(NULL,'x','{}','now')")
            self.assertEqual(count(), before + 1)

    def test_cached_segments_cannot_be_spoiled_by_a_caller(self):
        story = 'Первая фраза. Вторая фраза.'
        story_segments(story).clear()
        self.assertEqual(story_segments(story), ['Первая фраза.', 'Вторая фраза.'])


if __name__ == '__main__':
    unittest.main()
