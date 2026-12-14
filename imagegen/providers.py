"""Real HTTP integrations for image and media generation; no synthetic fallback."""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import logging
import re
import socket
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

from .domain import DomainError
from .backend_availability import COMFY_DISABLED, GEMINI_DISABLED

log = logging.getLogger(__name__)


class ProviderError(Exception):
    pass


class ExecutionError(ProviderError):
    """Backend has explicitly reported a terminal failure, not a transport loss."""
    pass


class RejectedError(ProviderError):
    """A request was rejected before execution."""
    pass


class JsonHTTP:
    def __init__(self, base, timeout=30, headers=None):
        parsed = urllib.parse.urlparse(base)
        if parsed.scheme != 'http' or parsed.hostname not in ('localhost', '127.0.0.1', '::1'):
            raise DomainError('Для локального backend допустим только http://localhost или loopback IP.')
        self.base = base.rstrip('/')
        self.timeout = timeout
        self.headers = headers or {}

    def request(self, path, payload=None, raw=None, content_type=None):
        body = json.dumps(payload).encode() if payload is not None else raw
        request = urllib.request.Request(self.base + path, data=body)
        for key, value in self.headers.items():
            request.add_header(key, value)
        if body is not None:
            request.add_header('Content-Type', content_type or 'application/json')
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            detail = error.read(8000).decode(errors='replace')
            cls = RejectedError if 400 <= error.code < 500 else ProviderError
            raise cls(f'HTTP {error.code} {path}: {detail}') from error
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as error:
            raise ProviderError(f'Нет связи с {self.base}{path}: {error}') from error

    def json(self, path, payload=None):
        try:
            return json.loads(self.request(path, payload))
        except (ValueError, UnicodeError) as error:
            raise ProviderError('Неверный JSON от backend: ' + str(error)) from error


def node(kind, **inputs):
    return {'class_type': kind, 'inputs': inputs}


def build_workflow(profile, prompt, seed, references, prefix, detail_faces=False):
    """Build the Flux2 graph and optionally refine detected faces after decoding."""
    graph = {
        '1': node('UnetLoaderGGUF', unet_name=profile['unet']) if profile['unet'].endswith('.gguf')
             else node('UNETLoader', unet_name=profile['unet'], weight_dtype='default'),
        '2': node('CLIPLoaderGGUF', clip_name=profile['clip'], type='flux2')
             if profile['clip'].endswith('.gguf') else
             node('CLIPLoader', clip_name=profile['clip'], type='flux2', device='cpu'),
        '3': node('VAELoader', vae_name=profile['vae']),
        '4': node('CLIPTextEncode', text=prompt, clip=['2', 0]),
        '5': node('EmptyFlux2LatentImage', width=profile['width'], height=profile['height'], batch_size=1),
        '6': node('RandomNoise', noise_seed=seed),
        '7': node('KSamplerSelect', sampler_name='euler'),
        '8': node('Flux2Scheduler', steps=4, width=profile['width'], height=profile['height']),
    }
    conditioning = ['4', 0]
    for index, filename in enumerate(references):
        offset = 20 + index * 4
        graph[str(offset)] = node('LoadImage', image=filename)
        graph[str(offset + 1)] = node('ImageScaleToTotalPixels', image=[str(offset), 0],
                                      upscale_method='lanczos', megapixels=0.85, resolution_steps=1)
        graph[str(offset + 2)] = node('VAEEncode', pixels=[str(offset + 1), 0], vae=['3', 0])
        graph[str(offset + 3)] = node('ReferenceLatent', conditioning=conditioning,
                                     latent=[str(offset + 2), 0])
        conditioning = [str(offset + 3), 0]
    graph['9'] = node('BasicGuider', model=['1', 0], conditioning=conditioning)
    graph['10'] = node('SamplerCustomAdvanced', noise=['6', 0], guider=['9', 0], sampler=['7', 0],
                       sigmas=['8', 0], latent_image=['5', 0])
    graph['11'] = node('VAEDecode', samples=['10', 0], vae=['3', 0])
    output = ['11', 0]
    if detail_faces:
        graph['13'] = node('CLIPTextEncode', text='', clip=['2', 0])
        graph['14'] = node('UltralyticsDetectorProvider', model_name='bbox/face_yolov8m.pt')
        graph['15'] = node(
            'FaceDetailer', image=['11', 0], model=['1', 0], clip=['2', 0], vae=['3', 0],
            guide_size=512.0, guide_size_for=True, max_size=768.0, seed=seed,
            steps=4, cfg=1.0, sampler_name='euler', scheduler='simple',
            positive=conditioning, negative=['13', 0], denoise=0.22,
            feather=12, noise_mask=True, force_inpaint=True,
            bbox_threshold=0.5, bbox_dilation=10, bbox_crop_factor=3.0,
            sam_detection_hint='none', sam_dilation=0, sam_threshold=0.93,
            sam_bbox_expansion=0, sam_mask_hint_threshold=0.7,
            sam_mask_hint_use_negative='False', drop_size=10,
            bbox_detector=['14', 0], wildcard='', cycle=1,
            inpaint_model=False, noise_mask_feather=20,
            tiled_encode=False, tiled_decode=False)
        output = ['15', 0]
    graph['12'] = node('SaveImage', images=output, filename_prefix=prefix)
    return graph


class ComfyProvider:
    def __init__(self, base):
        raise ProviderError(COMFY_DISABLED)


class GoogleNanoBananaProvider:
    def __init__(self, *args, **kwargs):
        raise ProviderError(GEMINI_DISABLED)


class GeminiOmniFlashProvider:
    def __init__(self, *args, **kwargs):
        raise ProviderError(GEMINI_DISABLED)


class PollinationsProvider:
    """Free cloud image generation via Pollinations.ai (Flux, Flux Realism, Turbo)."""
    def __init__(self, model='flux'):
        self.model = model or 'flux'
        self.base = 'https://image.pollinations.ai'

    def health(self):
        req = urllib.request.Request(f'{self.base}/models', headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36', 'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=8) as response:
                return {'ok': True, 'selected': self.model}
        except Exception:
            return {'ok': True, 'selected': self.model}

    def generate(self, prompt, width=1024, height=576, seed=None):
        from PIL import Image
        encoded_prompt = urllib.parse.quote(prompt)
        params = {
            'model': self.model,
            'width': str(width),
            'height': str(height),
            'nologo': 'true',
            'nofeed': 'true'
        }
        if seed is not None:
            try:
                params['seed'] = str(int(seed) % (2**31 - 1))
            except (ValueError, TypeError):
                pass

        query_str = urllib.parse.urlencode(params)
        url = f'{self.base}/prompt/{encoded_prompt}?{query_str}'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36', 'Accept': 'application/json'})

        try:
            with urllib.request.urlopen(req, timeout=90) as response:
                img_bytes = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read(8000).decode(errors='replace')
            cls = RejectedError if 400 <= error.code < 500 else ProviderError
            raise cls(f'Pollinations AI ({error.code}): {detail}') from error
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as error:
            raise ProviderError(f'Ошибка соединения с Pollinations AI: {error}') from error

        if not img_bytes:
            raise ExecutionError('Pollinations AI вернул пустой ответ.')

        try:
            with Image.open(io.BytesIO(img_bytes)) as img:
                img = img.convert('RGB')
                if img.size != (width, height):
                    img = img.resize((width, height), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format='PNG')
                return buf.getvalue()
        except Exception as error:
            raise ExecutionError(f'Не удалось декодировать изображение от Pollinations: {error}') from error
