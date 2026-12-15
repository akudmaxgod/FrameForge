"""Publish a checked tree as a descendant of the previous public snapshot."""
import argparse
from datetime import date
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys

from .updates import find_git, version

PROTECTED = re.compile(r'(^|/)(?:data|secrets)(/|$)|(^|/)(?:settings\.json(?:\..*)?|\.env(?!\.example$)(?:\..*)?|[^/]*\.sqlite(?:[-.].*)?)$', re.I)
KEY = re.compile(rb'(?:gsk_[A-Za-z0-9_-]{24,}|sk-[A-Za-z0-9_-]{29,}|AIza[A-Za-z0-9_-]{30,}|ghp_[A-Za-z0-9_]{20,}|xox[bp]-[A-Za-z0-9-]{16,})')
# Explicit synthetic markers used in test fixtures. Production files have no exceptions.
TEST_MARKERS = (b'_test_key', b'-test-key')
TEST_FIXTURES = {
    'tests/_retired/test_hybrid_analyzer_v2.py': {
        'cefffbd667e904d614ced6123ba6886eb86ff8a8fa1844f8a06c823f74f623d0',
        '6ac48c6d50d116abd1b710b46bda756f6a1f37dfd32d803cc718c9319a8bf47f',
    },
    'tests/test_source_review_resume.py': {
        'ff4f9ec1d90af08cf7e70971300fba3ad1ee61dea601b852312d19e169cb8624',
        '00adffc7f3b5f5d38f951061d28b8a5016f3ace06c5b818f599a449a5cc97bfc',
    },
}


def test_fixture(name, value):
    return name.startswith('tests/') and (
        any(marker in value.lower() for marker in TEST_MARKERS)
        or sha256(value).hexdigest() in TEST_FIXTURES.get(name, ())
    )


def publish(root, target, notes, dry_run=False, run_tests=False):
    executable = find_git()
    if not executable:
        raise ValueError('Git was not found.')

    def git(*args, raw=False):
        result = subprocess.run([executable, '-c', f'safe.directory={root.resolve().as_posix()}', *args],
                                cwd=root, check=True, stdout=subprocess.PIPE)
        return result.stdout if raw else result.stdout.decode('utf-8').strip()

    if git('branch', '--show-current') != 'master' or git('status', '--porcelain'):
        raise ValueError('Publish requires a clean master branch.')
    parent = git('rev-parse', '--verify', 'publish/main')
    if not dry_run:
        # Users fast-forward from GitHub main, so a release must continue it.
        git('fetch', 'origin', 'main')
        if git('rev-parse', 'FETCH_HEAD') != parent:
            raise ValueError('publish/main differs from GitHub main. Nothing was changed.')
    for entry in git('ls-tree', '-r', '-z', 'HEAD', raw=True).split(b'\0'):
        if not entry:
            continue
        mode, path = entry.split(b'\t', 1)
        name = path.decode('utf-8')
        if PROTECTED.search(name) or not mode.startswith((b'100644 blob ', b'100755 blob ')):
            raise ValueError(f'Forbidden release path: {name}')
        payload = git('cat-file', 'blob', mode.rsplit(b' ', 1)[-1].decode(), raw=True)
        if b'\0' in payload[:8192]:
            continue
        for match in KEY.finditer(payload):
            if not test_fixture(name, match[0]):
                raise ValueError(f'Possible credential in {name}.')
    lines = [line.strip() for line in notes.splitlines() if line.strip()]
    if not 1 <= len(lines) <= 5 or KEY.search(notes.encode()):
        raise ValueError('Supply one to five lines of release notes without credentials.')
    current_file = root / 'VERSION'
    current = version(current_file.read_text(encoding='utf-8-sig'))
    target = target or f'{current[0]}.{current[1]}.{current[2]+1}'
    previous_exists = bool(git('ls-tree', parent, '--', 'VERSION'))
    if version(target) < current or (previous_exists and version(target) <= version(git('show', f'{parent}:VERSION'))):
        raise ValueError('Release version must be newer than the published version.')
    if run_tests:
        subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'], cwd=root, check=True)
    if dry_run:
        # A dry run only checks: no file, commit or branch changes.
        print(f'DRY RUN: FrameForge {target} would be published on top of {parent}.', flush=True)
        print('Notes:\n' + '\n'.join('- ' + line for line in lines), flush=True)
        print('Checks passed: no protected files or credentials in the release tree.', flush=True)
        return
    changelog_file = root / 'CHANGELOG.md'
    changelog = changelog_file.read_text(encoding='utf-8-sig')
    body = re.sub(r'^# [^\n]*\n*', '', changelog)
    body = re.sub(rf'(?ms)^## {re.escape(target)}\s+[^\n]*\n.*?(?=^## |\Z)', '', body).lstrip()
    entry = '\n'.join('- ' + line for line in lines)
    current_file.write_text(target + '\n', encoding='utf-8')
    changelog_file.write_text(f'# Изменения FrameForge\n\n## {target} · {date.today()}\n\n{entry}\n\n{body}'.rstrip()+'\n', encoding='utf-8')
    git('add', '--', 'VERSION', 'CHANGELOG.md')
    if git('diff', '--cached', '--name-only'):
        git('commit', '-m', f'Release FrameForge {target}')
    tree = git('rev-parse', 'HEAD^{tree}')
    snapshot = git('commit-tree', tree, '-p', parent, '-m', f'FrameForge {target}')
    git('update-ref', 'refs/heads/publish/main', snapshot, parent)
    print(f'FrameForge {target}: {snapshot} (parent {parent})', flush=True)
    git('push', 'origin', 'publish/main:main')
    print('Published to GitHub main.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--version')
    parser.add_argument('--notes', required=True)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--run-tests', action='store_true')
    options = parser.parse_args()
    try:
        publish(Path(__file__).resolve().parents[1], options.version, options.notes, options.dry_run, options.run_tests)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
