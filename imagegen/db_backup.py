"""Daily safety copies of the project database.

Copies live in ``data/backups`` next to the database and are made while the
application works: SQLite's own backup reads one consistent snapshot, and in WAL
mode readers do not hold up writers.  To restore, close Mirage, keep the broken
``app.sqlite`` aside together with ``app.sqlite-wal`` and ``app.sqlite-shm``, and
put a copy in its place under the name ``app.sqlite``.
"""
import logging
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime

log = logging.getLogger(__name__)
KEEP = 3
EVERY_SECONDS = 20 * 3600
FIRST_DELAY = 180  # Let the application start in peace.
SPARE_BYTES = 5 * 1024 ** 3  # Never eat the last free space of the disk.
NAME = re.compile(r'app-\d{8}-\d{6}\.sqlite')


def copies(folder):
    """Finished copies, oldest first. Foreign files in the folder are ignored."""
    return sorted(path for path in folder.glob('app-*.sqlite') if NAME.fullmatch(path.name)) if folder.is_dir() else []


def make_copy(database, now=None):
    """Return the new copy, or None when it is too early or there is no room."""
    now = time.time() if now is None else now
    folder = database.parent / 'backups'
    existing = copies(folder)
    if existing and now - existing[-1].stat().st_mtime < EVERY_SECONDS:
        return None
    size = sum(path.stat().st_size for path in (database, database.with_name(database.name + '-wal')) if path.exists())
    if not size:
        return None
    if shutil.disk_usage(database.parent).free < size + SPARE_BYTES:
        log.warning('No room for a copy of the project database: %d MB needed', size // 1024 ** 2)
        return None
    folder.mkdir(exist_ok=True)
    target = folder / f"app-{datetime.fromtimestamp(now):%Y%m%d-%H%M%S}.sqlite"
    partial = target.with_suffix('.part')
    try:
        with closing(sqlite3.connect(database, timeout=30)) as source, closing(sqlite3.connect(partial)) as copy:
            source.backup(copy)
            # A single file is easier to restore than a file with a journal.
            copy.execute('PRAGMA journal_mode=DELETE')
            state = copy.execute('PRAGMA quick_check(1)').fetchone()[0]
        if state != 'ok':
            # The older copies may be the last good ones: keep them all.
            log.error('The project database did not pass its check: %s', state)
            partial.unlink(missing_ok=True)
            return None
        os.replace(partial, target)
        os.utime(target, (now, now))
    except (OSError, sqlite3.Error):
        partial.unlink(missing_ok=True)
        raise
    for old in copies(folder)[:-KEEP]:
        try:
            old.unlink()
        except OSError:
            log.warning('Could not remove an old database copy')
    log.info('Project database copied to %s', target.name)
    return target


def run_daily(database, stop):
    delay = FIRST_DELAY
    while not stop.wait(delay):
        delay = 3600
        try:
            make_copy(database)
        except Exception:
            log.exception('Could not copy the project database')


def trim_log(path, limit=20 * 1024 ** 2):
    """Start a new log when the old one is big; one previous log is kept."""
    try:
        if path.exists() and path.stat().st_size > limit:
            os.replace(path, path.with_name(path.name + '.1'))
    except OSError:
        pass  # Another program holds the log: keep appending.
