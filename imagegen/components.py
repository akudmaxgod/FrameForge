"""Installation profiles and verified optional model files."""
from contextvars import ContextVar
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
cpu_render = ContextVar('frameforge_cpu_render', default=False)
MIN_DRIVER = (576, 2)
CONFIG = 'backends/frameforge-components.json'
LEGACY = (
    'backends/models/qwen3-vl', 'backends/models/text_encoders', 'backends/llama-cuda',
    'backends/ollama-models', 'backends/ollama-identity', 'backends/ComfyUI', 'backends/comfy-venv',
    'backends/detector-venv', 'backends/detector-models', 'runtimes/detector',
)


def profile_from_probe(video, nvidia):
    cards = [item for item in video if isinstance(item, dict)]
    if nvidia:
        name, driver, memory = max(nvidia, key=lambda row: row[2])
        driver_tuple = tuple(int(part) for part in driver.split('.'))
        cuda = driver_tuple >= MIN_DRIVER
        return {'gpu': name, 'driver': driver, 'memory_mib': memory, 'cuda': cuda,
                'export': 'cuda' if cuda else 'cpu', 'voice': 'cuda' if cuda and memory >= 4096 else 'cpu',
                'driver_update': not cuda, 'min_driver': '576.02'}
    nvidia_detected = any('nvidia' in (item.get('Name') or '').lower() for item in cards)
    return {'gpu': ', '.join(item.get('Name') or '' for item in cards) or 'Видеокарта не определена',
            'driver': None, 'memory_mib': None, 'cuda': False, 'export': 'cpu', 'voice': 'cpu',
            'driver_update': nvidia_detected, 'min_driver': '576.02'}


def probe(command):
    try:
        return subprocess.check_output(command, text=True, encoding='utf-8', errors='replace',
                                       stderr=subprocess.DEVNULL, timeout=12,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def detect():
    raw = probe(['powershell.exe', '-NoProfile', '-Command',
                 '@(Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion) | ConvertTo-Json -Compress'])
    try:
        video = json.loads(raw or '[]')
    except ValueError:
        video = []
    candidates = (shutil.which('nvidia-smi'), str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/nvidia-smi.exe'),
                  str(Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'NVIDIA Corporation/NVSMI/nvidia-smi.exe'))
    executable = next((p for p in candidates if p and Path(p).is_file()), 'nvidia-smi')
    output = probe([executable, '--query-gpu=name,driver_version,memory.total', '--format=csv,noheader,nounits'])
    nvidia = [(name.strip(), driver.strip(), int(memory)) for name, driver, memory in
              (row for row in csv.reader(output.splitlines()) if len(row) == 3)
              if re.fullmatch(r'\s*\d+(?:\.\d+)+\s*', driver) and memory.strip().isdigit()]
    return profile_from_probe(video if isinstance(video, list) else [video], nvidia)


def load_config(root):
    path = root / CONFIG
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding='utf-8-sig'))


def installed_profile(root=ROOT):
    # Existing installations already run the CUDA path. Preserve it until the owner chooses a profile.
    return load_config(root).get('profile') or {'export': 'cuda', 'voice': 'cuda'}


def save_config(root, config):
    target = root / CONFIG
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(target)


def model_files(root):
    return json.loads((root/'MODEL_MANIFEST.json').read_text(encoding='utf-8'))['models']


def file_digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


SLOW_WINDOW_S = 60
SLOW_BYTES_PER_S = 256 << 10  # below this for a whole minute, reconnect and resume


def download(spec, target, *, opener=urlopen, attempts=8, clock=time.monotonic):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and file_digest(target) == spec['sha256']:
        return
    part = target.with_suffix(target.suffix + '.part')
    if part.exists() or part.is_symlink():
        reject_link(part)
    failures = 0
    while True:
        offset = part.stat().st_size if part.exists() else 0
        try:
            if offset == spec['bytes'] and file_digest(part) == spec['sha256']:
                part.replace(target)
                return
            if offset >= spec['bytes']:
                part.unlink()
                offset = 0
            headers = {'Range': f'bytes={offset}-'} if offset else {}
            with opener(Request(spec['url'], headers=headers), timeout=45) as response:
                resumed = offset and response.status == 206
                if resumed and not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
                    raise OSError('Сервер вернул неправильный диапазон.')
                received = offset if resumed else 0
                total_mb = spec['bytes'] / (1 << 20)
                window_start, window_bytes, last_notice = clock(), received, 0.0
                with part.open('ab' if resumed else 'wb') as file:
                    while chunk := response.read(256 << 10):
                        received += len(chunk)
                        if received > spec['bytes']:
                            raise OSError('Скачанный файл превышает ожидаемый размер.')
                        file.write(chunk)
                        moment = clock()
                        elapsed = moment - window_start
                        if moment - last_notice >= 5 or received == spec['bytes']:
                            speed = (received - window_bytes) / max(elapsed, 0.001) / (1 << 20)
                            print(f'{target.name}: {received * 100 // spec["bytes"]}% '
                                  f'({received / (1 << 20):.0f} / {total_mb:.0f} MB, {speed:.1f} MB/s)', flush=True)
                            last_notice = moment
                        if elapsed >= SLOW_WINDOW_S:
                            if (received - window_bytes) / elapsed < SLOW_BYTES_PER_S:
                                print(f'{target.name}: download is too slow, reconnecting...', flush=True)
                                raise TimeoutError('slow download')
                            window_start, window_bytes = moment, received
            if part.stat().st_size != spec['bytes']:
                raise OSError('Загрузка прервалась.')
            if file_digest(part) != spec['sha256']:
                part.unlink()
                raise OSError('Контрольная сумма модели не совпадает.')
            part.replace(target)
            return
        except OSError as error:
            grew = part.exists() and part.stat().st_size > offset
            if isinstance(error, TimeoutError) and str(error) == 'slow download' and grew:
                continue  # still moving: reconnect and resume without using up an attempt
            failures += 1
            if failures >= attempts:
                raise
            time.sleep(min(failures, 5))


def filesystem_path(root, relative):
    cursor = root.resolve()
    for part in Path(relative).parts:
        if part in ('..', '.', 'data') or not part or ':' in part or Path(part).is_absolute():
            raise ValueError('Недопустимый каталог компонента.')
        cursor /= part
        if cursor.exists() or cursor.is_symlink():
            reject_link(cursor)
    return cursor


def reject_link(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 1024:
        raise ValueError('Каталог компонента содержит ссылку или точку перенаправления.')


def tree_size(path):
    if not path.exists():
        return 0
    reject_link(path)
    if path.is_file():
        return path.stat().st_size
    return sum(tree_size(item) for item in path.iterdir())


def legacy_inventory(root):
    result = []
    for relative in LEGACY:
        try:
            size = tree_size(filesystem_path(root, relative))
        except (OSError, ValueError):
            continue
        if size:
            result.append({'path': relative, 'bytes': size})
    return result


def remove_legacy(root, requested):
    if not isinstance(requested, list) or not requested or any(path not in LEGACY for path in requested):
        raise ValueError('Выберите известные каталоги устаревших моделей.')
    paths = [filesystem_path(root, item) for item in dict.fromkeys(requested)]
    for path in paths:
        tree_size(path)
    for path in paths:
        if path.is_dir():
            shutil.rmtree(path)


def voice_specs(root, profile):
    models = model_files(root)
    return models['whisper'] + models['semantic_' + profile['voice']]


def selected_voice(root=ROOT):
    return bool(load_config(root).get('voice') or (root/'models/voice/turbo/model.bin').is_file())


def runtime_python(root):
    return root / ('.venv/Scripts/python.exe' if os.name == 'nt' else '.venv/bin/python')


def install_voice(root=ROOT):
    profile = installed_profile(root)
    python = runtime_python(root)
    voice = root / ('backends/voice-venv/Scripts/python.exe' if os.name == 'nt' else 'backends/voice-venv/bin/python')
    if not voice.is_file():
        subprocess.run([str(python), '-m', 'venv', str(voice.parents[1])], check=True, cwd=root)
    subprocess.run([str(voice), '-m', 'pip', 'install', '-r', 'requirements-voice.txt'], check=True, cwd=root)
    requirements = ['-r', 'requirements-semantic.txt']
    if profile['voice'] == 'cuda':
        requirements = ['-r', 'requirements-semantic-cuda.txt']
    subprocess.run([str(python), '-m', 'pip', 'install', *requirements], check=True, cwd=root)
    for item in voice_specs(root, profile):
        download(item, filesystem_path(root, item['path']))
    semantic = model_files(root)['semantic_' + profile['voice']]
    onnx = next(item for item in semantic if item['path'].endswith('.onnx'))
    base = root/'models/semantic-mini'
    spec = {'file': Path(onnx['path']).relative_to('models/semantic-mini').as_posix(), 'max_tokens':128,
            'sha256':{Path(item['path']).relative_to('models/semantic-mini').as_posix():item['sha256'] for item in semantic}}
    temporary = base/'MODEL.json.tmp'
    temporary.write_text(json.dumps(spec), encoding='utf-8')
    temporary.replace(base/'MODEL.json')
    config = load_config(root)
    config['voice'] = True
    save_config(root, config)


def voice_status(root=ROOT, verify=False):
    specs = voice_specs(root, installed_profile(root))
    files = [root / item['path'] for item in specs]
    if not selected_voice(root):
        status = 'not_installed'
    else:
        voice_python = root / ('backends/voice-venv/Scripts/python.exe' if os.name == 'nt' else 'backends/voice-venv/bin/python')
        present = voice_python.is_file() and (root/'models/semantic-mini/MODEL.json').is_file()
        present = present and all(path.is_file() and path.stat().st_size == item['bytes'] for path,item in zip(files,specs))
        if verify and present:
            present = all(file_digest(path) == item['sha256'] for path,item in zip(files,specs))
        status = 'installed' if present else 'broken'
    return {'status':status, 'bytes':sum(item['bytes'] for item in specs)}


def remove_voice(root=ROOT):
    files = {item['path'] for group in model_files(root).values() for item in group if item['path'].startswith(('models/voice/turbo/', 'models/semantic-mini/'))}
    files.add('models/semantic-mini/MODEL.json')
    targets = [filesystem_path(root, item) for item in files]
    for item in targets:
        if item.is_file():
            item.unlink()
    config = load_config(root)
    config['voice'] = False
    save_config(root, config)


def face_status(root=ROOT, data_root=None, verify=False):
    manifest = json.loads((root/'MODEL_MANIFEST.json').read_text(encoding='utf-8'))['face']
    folders = [root/'models/insightface/models/buffalo_l']
    if data_root is not None:
        folders.append(data_root/'models/insightface/models/buffalo_l')
    status = 'not_installed'
    for folder in folders:
        if not folder.is_dir():
            continue
        files = [(folder / Path(spec['path']).name, spec) for spec in manifest['files']]
        if all(path.is_file() and path.stat().st_size == spec['bytes'] and
               (not verify or file_digest(path) == spec['sha256']) for path, spec in files):
            status = 'installed'
            break
        status = 'broken'
    return {'status':status,'bytes':sum(spec['bytes'] for spec in manifest['files'])}


FACE_DEPENDENCIES = ('onnx', 'scikit-image', 'scipy', 'tqdm', 'requests')


def install_faces(root=ROOT):
    import zipfile
    manifest = json.loads((root/'MODEL_MANIFEST.json').read_text(encoding='utf-8'))['face']
    archive = filesystem_path(root,'models/insightface/buffalo_l.zip')
    download(manifest['archive'],archive)
    with zipfile.ZipFile(archive) as package:
        for item in manifest['files']:
            target = filesystem_path(root,item['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_suffix('.part')
            if part.exists() or part.is_symlink():
                reject_link(part)
            with package.open(item['member']) as source, part.open('wb') as out:
                shutil.copyfileobj(source,out)
            if part.stat().st_size != item['bytes'] or file_digest(part) != item['sha256']:
                raise ValueError('Контрольная сумма модели лиц не совпадает.')
            part.replace(target)
    python = str(runtime_python(root))
    requirements = ('requirements-semantic-cuda.txt' if installed_profile(root)['voice']=='cuda'
                    else 'requirements-semantic.txt')
    # insightface pulls opencv-python and CPU onnxruntime, which overwrite the
    # cv2 / onnxruntime folders FrameForge already has (headless OpenCV, GPU
    # runtime). Install it alone and add only the dependencies it lacks.
    subprocess.run([python,'-m','pip','install','-r',requirements,*FACE_DEPENDENCIES],check=True,cwd=root)
    subprocess.run([python,'-m','pip','install','--no-deps','insightface>=2.0'],check=True,cwd=root)
    # Repair an earlier attempt that let opencv-python overwrite cv2.
    probe = subprocess.run([python,'-c','import importlib.metadata as m; m.version("opencv-python")'],
                           cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if probe.returncode == 0:
        subprocess.run([python,'-m','pip','uninstall','-y','opencv-python'],check=True,cwd=root)
        subprocess.run([python,'-m','pip','install','--force-reinstall','--no-deps',
                        'opencv-python-headless>=4.10,<5'],check=True,cwd=root)
    archive.unlink()


def remove_faces(root=ROOT):
    manifest = json.loads((root/'MODEL_MANIFEST.json').read_text(encoding='utf-8'))['face']
    targets = [filesystem_path(root,item['path']) for item in manifest['files']]
    for target in targets:
        if target.is_file():
            target.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('detect','configure','install-voice','install-faces'))
    parser.add_argument('--cpu', action='store_true')
    args = parser.parse_args()
    if args.operation == 'install-faces':
        install_faces()
    elif args.operation == 'install-voice':
        install_voice()
    else:
        detected = detect()
        if args.cpu:
            detected.update(export='cpu', voice='cpu')
        if args.operation == 'configure':
            config = load_config(ROOT)
            config['profile'] = detected
            save_config(ROOT, config)
        print(json.dumps(detected, ensure_ascii=True))


if __name__ == '__main__':
    main()
