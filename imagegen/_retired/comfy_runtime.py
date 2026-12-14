"""Archived process launcher for ComfyUI."""
import os
from imagegen.providers import ProviderError

def ensure_comfy(self, settings):
    if settings.get('local_image_generation_enabled') is False:
        raise ProviderError('Локальный генератор удалён. Выберите Google Flow.')
    self._stop('text')
    self._stop_recorded_text_process()
    if self.comfy and self.comfy.poll() is None:
        return
    self._stop_recorded_comfy_process()
    candidates = sorted((self.backends / 'ComfyUI').glob('Comfy-Org-ComfyUI-*'))
    python = self.backends / 'comfy-venv' / 'Scripts' / 'python.exe'
    config = self.backends / 'extra_model_paths.yaml'
    if not candidates or not python.is_file():
        raise ProviderError('ComfyUI не установлен полностью. Запустите Install.ps1.')
    model_root = (self.backends / 'models').as_posix()
    config.write_text(
        f'image_generator_models:\n  base_path: "{model_root}"\n'
        '  diffusion_models: diffusion_models\n  text_encoders: text_encoders\n  vae: vae\n',
        encoding='utf-8')
    source = candidates[-1]
    environment = os.environ.copy()
    # Ultralytics otherwise writes to %APPDATA%, which is not available to a
    # packaged/sandboxed application. Keep all detector state with our data.
    yolo_config = self.root / 'data' / 'ultralytics'
    yolo_config.mkdir(parents=True, exist_ok=True)
    environment['YOLO_CONFIG_DIR'] = str(yolo_config)
    self.comfy = self._launch([
        str(python), str(source / 'main.py'), '--listen', '127.0.0.1', '--port', '8188',
        '--disable-auto-launch', '--lowvram', '--preview-method', 'none',
        '--extra-model-paths-config', str(config)
    ], source, self.root / 'data' / 'comfyui.log', environment)
    temporary_pid = self._comfy_pid_path.with_suffix('.tmp')
    temporary_pid.write_text(str(self.comfy.pid), encoding='utf-8')
    temporary_pid.replace(self._comfy_pid_path)
    self._wait(settings['comfy_url'], '/system_stats', self.comfy, 'ComfyUI')
