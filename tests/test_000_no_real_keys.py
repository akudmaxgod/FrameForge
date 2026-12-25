"""Goes first in `discover -s tests`, where the package file is not imported."""
import os
from pathlib import Path
import runpy
import unittest

runpy.run_path(str(Path(__file__).with_name('__init__.py')))


class KeysTest(unittest.TestCase):
    def test_no_real_keys(self):
        import imagegen.service  # noqa: F401  it reads .env
        self.assertFalse(os.environ.get('DEEPSEEK_API_KEY'))


if __name__ == '__main__':
    unittest.main()
