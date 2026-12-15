"""GitHub release discovery and conservative fast-forward updates."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler

REPO = 'akudmaxgod/FrameForge'
URL = f'https://github.com/{REPO}'
RAW = f'https://raw.githubusercontent.com/{REPO}/main'
VERSION_PATTERN = r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
INSTALL_GIT = ['winget', 'install', '--id', 'Git.Git', '-e', '--source', 'winget',
               '--accept-package-agreements', '--accept-source-agreements']


def version(value):
    match = re.fullmatch(VERSION_PATTERN, value.strip())
    if not match:
        raise ValueError('Ожидалась версия вида 0.3.0.')
    return tuple(map(int, match.groups()))


def release_notes(changelog, target):
    for section in re.split(r'(?m)^##\s+', changelog)[1:]:
        title, _, body = section.partition('\n')
        if re.match(rf'\[?v?{re.escape(target)}(?:\]|\s|$)', title):
            return '\n'.join(line.strip().lstrip('-* ').strip() for line in body.splitlines()
                             if line.strip())[:2000]
    return ''


def find_git():
    paths = [shutil.which('git')]
    for root in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        if os.environ.get(root):
            paths.append(str(Path(os.environ[root]) / ('Programs/Git/cmd/git.exe' if root == 'LOCALAPPDATA' else 'Git/cmd/git.exe')))
    paths.append(str(Path.home() / '.cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe'))
    return next((str(Path(p).resolve()) for p in paths if p and Path(p).is_file()), None)


class Updates:
    def __init__(self, root):
        self.root = Path(root)
        self.local = (self.root / 'VERSION').read_text(encoding='utf-8-sig').strip()
        self.lock = threading.Lock()
        self.checked = 0
        self.remote = {'latest': None, 'notes': '', 'check_error': None, 'checked_at': None}
        self.install = None
        self.restart_required = False

    def git(self, *args, timeout=20):
        executable = find_git()
        if not executable:
            raise ValueError('Для обновлений нужен Git.')
        return subprocess.run([executable, *args], cwd=self.root, check=True, text=True,
                              encoding='utf-8', errors='replace', capture_output=True, timeout=timeout,
                              env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'}).stdout.strip()

    def mode(self):
        if not (self.root / '.git').exists():
            return 'zip'
        if not find_git():
            return 'no_git'
        try:
            upstream = self.git('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}')
            origin = self.git('remote', 'get-url', 'origin').removesuffix('.git').rstrip('/')
        except (subprocess.SubprocessError, OSError):
            return 'developer'
        return 'clone' if upstream == 'origin/main' and origin.lower() == URL.lower() else 'developer'

    def download(self, name):
        request = Request(f'{RAW}/{name}', headers={'User-Agent': f'FrameForge/{self.local}'})
        with build_opener(ProxyHandler({})).open(request, timeout=5) as response:
            return response.read(65536).decode('utf-8-sig')

    def run_daily(self, shutdown):
        while not shutdown.is_set():
            self.state()
            shutdown.wait(86400)

    def state(self, force=False):
        with self.lock:
            now = time.time()
            if force or not self.checked or now - self.checked >= 86400:
                self.checked = now
                self.remote['checked_at'] = datetime.fromtimestamp(now, timezone.utc).isoformat()
                try:
                    latest = self.download('VERSION').strip()
                    version(latest)
                    notes = release_notes(self.download('CHANGELOG.md'), latest)
                    self.remote.update(latest=latest, notes=notes, check_error=None)
                except (OSError, ValueError):
                    self.remote['check_error'] = 'Не удалось проверить обновления GitHub. Повторите позже.'
            git_version = None
            if find_git():
                try:
                    git_version = self.git('--version')
                except (OSError, subprocess.SubprocessError):
                    pass
            install = self.install
            return {**self.remote, 'current': self.local, 'mode': self.mode(), 'git': git_version,
                    'winget': bool(shutil.which('winget')), 'changelog': f'{URL}/blob/main/CHANGELOG.md',
                    'available': bool(self.remote['latest'] and version(self.remote['latest']) > version(self.local)),
                    'install_status': None if install is None else ('running' if install.poll() is None else
                                      'completed' if install.returncode == 0 else 'failed'),
                    'restart_required': self.restart_required}

    def install_git(self):
        with self.lock:
            if find_git():
                return
            executable = shutil.which('winget')
            if not executable:
                raise ValueError('winget недоступен. Установите Git вручную.')
            if self.install is None or self.install.poll() is not None:
                self.install = subprocess.Popen([executable, *INSTALL_GIT[1:]], cwd=self.root,
                                                creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))

    def apply(self, busy=lambda: None):
        with self.lock:
            if self.restart_required:
                raise ValueError('Перезапустите FrameForge после обновления.')
            if reason := busy():
                raise ValueError(f'Дождитесь окончания работы: {reason}.')
            if self.mode() != 'clone':
                raise ValueError('Обновление доступно для git-клона FrameForge, отслеживающего origin/main.')
            if self.git('status', '--porcelain', '--untracked-files=no'):
                raise ValueError('Есть локальные изменения в отслеживаемых файлах.')
            self.git('fetch', 'origin', timeout=120)
            target = self.git('rev-parse', 'origin/main')
            latest = self.git('show', f'{target}:VERSION').strip()
            if version(latest) < version(self.local):
                raise ValueError('На GitHub опубликована более старая версия.')
            changes = self.git('diff', '--name-only', 'HEAD', target).splitlines()
            protected = re.compile(r'(^|/)(data|models|backends|runtimes|\.venv|secrets)(/|$)|(^|/)(settings\.json(?:\..+)?|\.env(?!\.example$)(?:\..*)?|[^/]+\.sqlite(?:[-.].*)?)$')
            if any(protected.search(path) for path in changes):
                raise ValueError('Обновление затрагивает локальные файлы. Установка остановлена.')
            ignored = set(self.git('ls-files', '--others', '--ignored', '--exclude-standard').splitlines())
            if any(path in ignored for path in changes):
                raise ValueError('Обновление затрагивает локальные игнорируемые файлы.')
            requirements = [p for p in changes if re.fullmatch(r'requirements[^/]*\.txt', p)]
            if not changes and target == self.git('rev-parse', 'HEAD'):
                return {'version': latest, 'message': f'Уже установлена версия {latest}.'}
            self.git('merge', '--ff-only', '--no-overwrite-ignore', target, timeout=120)
            self.restart_required = True
            from .components import installed_profile
            requirements = [p for p in requirements if (self.root / p).is_file() and
                            (p == 'requirements.txt' or p == 'requirements-gpu.txt' and
                             installed_profile(self.root)['export'] == 'cuda')]
            if requirements:
                python = self.root / '.venv/Scripts/python.exe'
                try:
                    subprocess.run([str(python), '-m', 'pip', 'install', *(
                        flag for p in requirements for flag in ('-r', p))],
                        cwd=self.root, check=True, timeout=900)
                except (OSError, subprocess.SubprocessError):
                    raise ValueError('Код обновлён, но зависимости не установились. Запустите Install.ps1 перед перезапуском.') from None
            from .components import selected_voice
            if selected_voice(self.root) and any(p in changes for p in
                    ('MODEL_MANIFEST.json', 'requirements-voice.txt', 'requirements-semantic.txt',
                     'requirements-semantic-cuda.txt', 'requirements-gpu.txt')):
                try:
                    subprocess.run([str(self.root/'.venv/Scripts/python.exe'), '-m', 'imagegen.components', 'install-voice'],
                                   cwd=self.root, check=True, timeout=7200)
                except (OSError, subprocess.SubprocessError):
                    raise ValueError('Код обновлён. Переустановите компонент «Голос» через Setup.cmd.') from None
            return {'version': latest, 'message': f'Обновлено до {latest}. Перезапустите FrameForge.'}


def main():
    # Console recovery runs only with the application closed.
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, getattr(socket, 'SO_EXCLUSIVEADDRUSE', socket.SO_REUSEADDR), 1)
        try:
            probe.bind(('127.0.0.1', 8765))
            probe.listen()
        except OSError:
            sys.exit('Закройте FrameForge или обновитесь из настроек приложения.')
        try:
            print(Updates(Path(__file__).resolve().parents[1]).apply()['message'])
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            sys.exit(str(error) if isinstance(error, ValueError) else 'Обновление не удалось. Проверьте Git и сеть.')


if __name__ == '__main__':
    main()
