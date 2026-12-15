import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from imagegen.publish import publish
from imagegen.updates import find_git


@unittest.skipUnless(find_git(), 'Git is required')
class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.origin, self.root = base / 'origin.git', base / 'work'
        self.git_bin = find_git()
        self.sh(base, 'init', '--bare', '-b', 'main', str(self.origin))
        self.sh(base, 'init', '-b', 'master', str(self.root))
        for key, value in (('user.name', 'Test'), ('user.email', 'test@example.invalid')):
            self.git('config', key, value)
        (self.root / 'VERSION').write_text('0.3.0\n', encoding='utf-8')
        (self.root / 'CHANGELOG.md').write_text('# Изменения FrameForge\n', encoding='utf-8')
        (self.root / 'app.py').write_text('print(1)\n', encoding='utf-8')
        self.git('add', '.'); self.git('commit', '-qm', 'start')
        first = self.git('commit-tree', 'HEAD^{tree}', '-m', 'FrameForge 0.3.0')
        self.git('branch', 'publish/main', first)
        self.git('remote', 'add', 'origin', str(self.origin))
        self.git('push', '-q', 'origin', 'publish/main:main')

    def tearDown(self):
        self.tmp.cleanup()

    def sh(self, cwd, *args):
        return subprocess.run([self.git_bin, *args], cwd=cwd, check=True, capture_output=True,
                              text=True).stdout.strip()

    def git(self, *args):
        return self.sh(self.root, '-c', f'safe.directory={self.root.as_posix()}', *args)

    def release(self, **options):
        with contextlib.redirect_stdout(io.StringIO()):
            publish(self.root, '0.3.1', 'Новая кнопка', **options)

    def test_dry_run_changes_nothing(self):
        before = (self.git('rev-parse', 'master'), self.git('rev-parse', 'publish/main'),
                  (self.root / 'VERSION').read_text(encoding='utf-8'))
        self.release(dry_run=True)
        after = (self.git('rev-parse', 'master'), self.git('rev-parse', 'publish/main'),
                 (self.root / 'VERSION').read_text(encoding='utf-8'))
        self.assertEqual(before, after)
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_release_continues_github_main(self):
        published = self.sh(self.origin, 'rev-parse', 'main')
        self.release()
        head = self.sh(self.origin, 'rev-parse', 'main')
        self.assertEqual(self.sh(self.origin, 'rev-parse', 'main^'), published)
        self.assertEqual(self.sh(self.origin, 'show', f'{head}:VERSION'), '0.3.1')

    def test_credential_blocks_release_without_changes(self):
        (self.root / 'config.py').write_text('KEY = "gsk_' + 'A1b2C3d4' * 6 + '"\n', encoding='utf-8')
        self.git('add', '.'); self.git('commit', '-qm', 'oops')
        master = self.git('rev-parse', 'master')
        with self.assertRaises(ValueError):
            self.release()
        self.assertEqual(self.git('rev-parse', 'master'), master)

    def test_stale_publish_branch_is_refused(self):
        self.git('update-ref', 'refs/heads/publish/main', self.git('commit-tree', 'HEAD^{tree}', '-m', 'other'))
        with self.assertRaises(ValueError):
            self.release()


if __name__ == '__main__':
    unittest.main()
