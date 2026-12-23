import os
import sqlite3
import tempfile
import threading
import unittest
from collections import namedtuple
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from imagegen import db_backup

DAY = 86400


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'app.sqlite'
        self.source = sqlite3.connect(self.path); self.addCleanup(self.source.close)
        self.source.execute('PRAGMA journal_mode=WAL')
        self.source.execute('CREATE TABLE t(n)'); self.source.execute('INSERT INTO t VALUES (1)'); self.source.commit()
        self.folder = self.path.parent / 'backups'

    def rows(self, path):
        with closing(sqlite3.connect(path)) as copy:
            return copy.execute('SELECT COUNT(*) FROM t').fetchone()[0]

    def test_copy_contains_data_that_is_still_in_the_journal(self):
        copy = db_backup.make_copy(self.path)
        self.assertEqual(1, self.rows(copy))
        self.assertEqual([copy], list(self.folder.iterdir()))

    def test_once_a_day_and_only_three_copies_are_kept(self):
        other = self.path.parent / 'backups' / 'app-my-own.sqlite'
        for day in range(5):
            self.assertIsNotNone(db_backup.make_copy(self.path, now=1_800_000_000 + day * DAY))
            self.assertIsNone(db_backup.make_copy(self.path, now=1_800_000_000 + day * DAY + 3600))
            other.write_bytes(b'mine')
        self.assertEqual(3, len(db_backup.copies(self.folder)))
        self.assertTrue(other.exists(), 'files of the user are never removed')

    def test_full_disk_is_left_alone(self):
        usage = namedtuple('usage', 'total used free')(1, 1, 1024)
        with patch('imagegen.db_backup.shutil.disk_usage', return_value=usage):
            self.assertIsNone(db_backup.make_copy(self.path))
        self.assertFalse(self.folder.exists())

    def test_broken_database_does_not_push_out_good_copies(self):
        good = [db_backup.make_copy(self.path, now=1_800_000_000 + day * DAY) for day in range(3)]
        real = sqlite3.connect

        class Broken(sqlite3.Connection):
            def execute(self, sql, *args):
                return super().execute("SELECT 'page 7 is broken'" if 'quick_check' in sql else sql, *args)
        with patch('imagegen.db_backup.sqlite3.connect', lambda *a, **k: real(*a, factory=Broken, **k)), self.assertLogs(level='ERROR'):
            self.assertIsNone(db_backup.make_copy(self.path, now=1_800_000_000 + 9 * DAY))
        self.assertEqual(good, list(sorted(self.folder.iterdir())))

    def test_work_continues_while_copying(self):
        stop, errors = threading.Event(), []

        def write():
            with closing(sqlite3.connect(self.path, timeout=5)) as connection:
                while not stop.is_set():
                    try:
                        connection.execute('INSERT INTO t VALUES (2)'); connection.commit()
                    except sqlite3.Error as error:
                        errors.append(error)
        writer = threading.Thread(target=write); writer.start()
        try:
            copy = db_backup.make_copy(self.path)
        finally:
            stop.set(); writer.join()
        self.assertEqual([], errors); self.assertGreaterEqual(self.rows(copy), 1)

    def test_big_log_is_replaced(self):
        log = self.path.parent / 'app.log'; log.write_bytes(b'x' * 50)
        db_backup.trim_log(log, limit=100); self.assertTrue(log.exists())
        db_backup.trim_log(log, limit=10); self.assertFalse(log.exists())
        self.assertEqual(50, os.path.getsize(str(log) + '.1'))


if __name__ == '__main__':
    unittest.main()
