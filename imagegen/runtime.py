"""Own the bundled local inference processes and never expose them off loopback."""
import logging
import os
import subprocess
import time
import secrets
import re
from pathlib import Path

from .studio_processes import spawn
from .providers import JsonHTTP, ProviderError

log = logging.getLogger(__name__)


class RuntimeManager:
    def __init__(self, application_root):
        self.root = Path(application_root).resolve()
        self.backends = self.root / 'backends'
        self.comfy = None
        self.text = None
        self.log_handles = []
        key_path = self.root / 'data' / 'runtime-api-key'
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.is_file():
            self.text_key = key_path.read_text(encoding='utf-8').strip()
        else:
            self.text_key = secrets.token_urlsafe(32)
            temporary = key_path.with_suffix('.tmp')
            temporary.write_text(self.text_key, encoding='utf-8')
            temporary.replace(key_path)
        if len(self.text_key) < 32:
            raise ProviderError('Повреждён локальный ключ backend. Удалите data/runtime-api-key и перезапустите приложение.')

    @property
    def _text_pid_path(self):
        return self.root / 'data' / 'llama-server.pid'

    @property
    def _comfy_pid_path(self):
        return self.root / 'data' / 'comfyui.pid'

    def _listening_pids(self, port):
        if os.name != 'nt':
            return set()
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            result = subprocess.run(['netstat', '-ano'], capture_output=True, text=True, errors='replace',
                                    timeout=10, creationflags=flags, check=False)
        except (OSError, subprocess.SubprocessError):
            return set()
        pattern = re.compile(rf'^\s*TCP\s+\S*:{port}\s+\S+\s+LISTENING\s+(\d+)\s*$', re.I)
        return {int(match.group(1)) for line in result.stdout.splitlines()
                if (match := pattern.match(line))}

    def _task_name(self, pid):
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        result = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV', '/NH'],
                                capture_output=True, text=True, errors='replace', timeout=10,
                                creationflags=flags, check=False)
        match = re.match(r'^"([^"]+)"', result.stdout.strip())
        return match.group(1).lower() if match else ''

    def _kill_pid(self, pid):
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        subprocess.run(['taskkill', '/PID', str(pid), '/F'], capture_output=True,
                       timeout=15, creationflags=flags, check=False)

    def _stop_recorded_text_process(self):
        """Stop this application's local Ollama or legacy llama.cpp server."""
        pid_path = self._text_pid_path
        if not pid_path.is_file():
            return
        try:
            pid = int(pid_path.read_text(encoding='utf-8').strip())
            if pid in self._listening_pids(11435) and self._task_name(pid) in {'llama-server.exe', 'ollama.exe'}:
                self._kill_pid(pid)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            log.warning('Could not clean recorded local text process: %s', error)
        finally:
            pid_path.unlink(missing_ok=True)

    def _stop_recorded_comfy_process(self):
        """Stop an earlier bundled ComfyUI after verifying its local endpoint."""
        pid_path = self._comfy_pid_path
        try:
            pids = self._listening_pids(8188)
            if pid_path.is_file():
                recorded = int(pid_path.read_text(encoding='utf-8').strip())
                if recorded in pids:
                    pids = {recorded}
            if not pids:
                return
            stats = JsonHTTP('http://127.0.0.1:8188', 3).json('/system_stats')
            argv = stats.get('system', {}).get('argv', [])
            expected = str((self.backends / 'ComfyUI').resolve()).lower()
            if not argv or expected not in str(argv[0]).lower():
                return
            for pid in pids:
                if self._task_name(pid) in {'python.exe', 'pythonw.exe'}:
                    self._kill_pid(pid)
        except (ProviderError, OSError, ValueError, subprocess.SubprocessError) as error:
            log.warning('Could not clean recorded ComfyUI process: %s', error)
        finally:
            pid_path.unlink(missing_ok=True)

    def _wait(self, url, path, process, label, timeout=180, headers=None):
        deadline = time.monotonic() + timeout
        last_error = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise ProviderError(f'{label} завершился с кодом {process.returncode}. Проверьте журнал backend.')
            try:
                return JsonHTTP(url, 3, headers).json(path)
            except ProviderError as error:
                last_error = error
                time.sleep(1)
        raise ProviderError(f'{label} не запустился за {timeout} секунд: {last_error}')

    def _stop(self, name):
        process = getattr(self, name)
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        setattr(self, name, None)
        if name == 'text' and process is not None:
            self._text_pid_path.unlink(missing_ok=True)
        if name == 'comfy' and process is not None:
            self._comfy_pid_path.unlink(missing_ok=True)

    def stop_all(self):
        self._stop('text')
        self._stop_recorded_text_process()
        self._stop('comfy')
        self._stop_recorded_comfy_process()
        for handle in self.log_handles:
            handle.close()
        self.log_handles.clear()

    def _launch(self, command, cwd, logfile, env=None):
        logfile.parent.mkdir(parents=True, exist_ok=True)
        handle = logfile.open('a', encoding='utf-8')
        self.log_handles.append(handle)
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        return spawn(command, cwd=cwd, stdout=handle, stderr=subprocess.STDOUT,
                                creationflags=flags, env=env or os.environ.copy())

    def ensure_text(self, settings):
        """DeepSeek runs as a cloud API; no local text server process is needed."""
        return

    def ensure_comfy(self, settings):
        from .backend_availability import COMFY_DISABLED
        raise ProviderError(COMFY_DISABLED)
