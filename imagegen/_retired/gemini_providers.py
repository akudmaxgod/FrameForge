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

from imagegen.domain import DomainError
from .google_keys import GeminiKeyPool, GeminiPoolError

from imagegen.providers import ExecutionError, ProviderError, RejectedError

class GoogleNanoBananaProvider:
    """Cloud image generation and character editing via Google Gemini multimodal API."""
    def __init__(self, api_key, model='gemini-3.1-flash-image', extra_api_keys='', *, dispatcher=None, project_id='application'):
        self.key_pool = GeminiKeyPool(api_key, extra_api_keys, dispatcher=dispatcher, project_id=project_id, category='image_api')
        if not self.key_pool.keys:
            raise DomainError('API-ключ Google не указан в настройках.')
        self.api_key = self.key_pool.keys[0]
        self.model = model or 'gemini-3.1-flash-image'
        self.endpoint = f'https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent'

    def health(self):
        try:
            data = self.key_pool.json('https://generativelanguage.googleapis.com/v1beta/models', model=self.model, timeout=10)
            models = [m.get('name', '').split('/')[-1] for m in data.get('models', [])]
            return {'ok': True, 'models_count': len(models), 'selected': self.model}
        except GeminiPoolError as error:
            raise ProviderError(str(error)) from None

    def generate(self, prompt, references=None, width=1024, height=576, seed=None):
        from PIL import Image
        parts = [{'text': prompt}]
        if references:
            for item in references:
                img_data = item.get('data') if isinstance(item, dict) else item
                if isinstance(img_data, bytes):
                    b64 = base64.b64encode(img_data).decode('ascii')
                    parts.append({
                        'inline_data': {
                            'mime_type': 'image/png',
                            'data': b64
                        }
                    })

        payload = {
            'contents': [{'parts': parts}],
            'generationConfig': {
                'responseModalities': ['IMAGE']
            }
        }
        if seed is not None:
            try:
                payload['generationConfig']['seed'] = int(seed) % (2**31 - 1)
            except (ValueError, TypeError):
                pass

        try:
            data = self.key_pool.json(self.endpoint, payload, model=self.model, timeout=60)
        except GeminiPoolError as error:
            cls = RejectedError if error.status and 400 <= error.status < 500 and error.status != 429 else ProviderError
            raise cls(str(error)) from None

        candidates = data.get('candidates', [])
        if not candidates:
            feedback = data.get('promptFeedback', {})
            raise RejectedError(f'Google API не вернул кандидатов генерации: {feedback}')

        candidate = candidates[0]
        content_parts = candidate.get('content', {}).get('parts', [])
        img_b64 = None
        for p in content_parts:
            inline = p.get('inlineData') or p.get('inline_data')
            if inline and inline.get('data'):
                img_b64 = inline['data']
                break

        if not img_b64:
            finish_reason = candidate.get('finishReason', 'UNKNOWN')
            raise ExecutionError(f'Google Nano Banana не сформировал изображение (причина: {finish_reason}).')

        raw_img_bytes = base64.b64decode(img_b64)
        with Image.open(io.BytesIO(raw_img_bytes)) as img:
            img = img.convert('RGB')
            if img.size != (width, height):
                img = img.resize((width, height), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format='PNG')
            return buf.getvalue()


class GeminiOmniFlashProvider:
    """Gemini Interactions API adapter for real Omni image-to-video requests."""
    model = 'gemini-omni-1.1-flash'
    endpoint = 'https://generativelanguage.googleapis.com/v1beta/interactions'

    def __init__(self, api_key, request=None, *, dispatcher=None, project_id='application'):
        if not api_key:
            raise DomainError('API-ключ Google не указан для Omni 1.1 Flash.')
        self.api_key = api_key.strip()
        self.key_pool = GeminiKeyPool(self.api_key, dispatcher=dispatcher, project_id=project_id, category='animation_api')
        self.dispatcher = dispatcher
        self._request = request or self._http_request

    def _http_request(self, payload):
        if self.dispatcher is not None:
            try:
                return self.key_pool.json(self.endpoint, payload, model=self.model, timeout=180)
            except GeminiPoolError as error:
                raise ProviderError(str(error)) from None
        url = self.endpoint
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'x-goog-api-key': self.api_key}
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as response:
                return json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as error:
            detail = error.read(8000).decode(errors='replace')
            try:
                detail = json.loads(detail).get('error', {}).get('message', detail)
            except Exception:
                pass
            cls = RejectedError if 400 <= error.code < 500 else ProviderError
            raise cls(f'Gemini Omni ({error.code}): {detail}') from error
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as error:
            raise ProviderError(f'Нет связи с Gemini Omni: {error}') from error

    def image_to_video(self, prompt, image_bytes, mime_type='image/png', *, resolution='720p', duration_seconds=6):
        if resolution not in ('360p', '720p'):
            raise DomainError('Omni поддерживает 360p или 720p.')
        if duration_seconds not in (4, 6, 8, 10):
            raise DomainError('Omni поддерживает длительность 4, 6, 8 или 10 секунд.')
        payload = {
            'model': self.model,
            'input': [{
                'role': 'user',
                'parts': [
                    {'text': prompt},
                    {'inlineData': {'mimeType': mime_type, 'data': base64.b64encode(image_bytes).decode('ascii')}}
                ]
            }],
            'generationConfig': {'responseModalities': ['VIDEO'], 'video': {
                'resolution': resolution, 'durationSeconds': duration_seconds
            }}
        }
        data = self._request(payload)
        candidates = data.get('outputs') or data.get('candidates') or data.get('response', {}).get('outputs') or []
        for candidate in candidates:
            content = candidate.get('content', candidate)
            parts = content.get('parts', []) if isinstance(content, dict) else []
            for part in parts:
                inline = part.get('inlineData') or part.get('inline_data') or part.get('video')
                if isinstance(inline, dict) and inline.get('data'):
                    mime = inline.get('mimeType') or inline.get('mime_type') or 'video/mp4'
                    if not str(mime).startswith('video/'):
                        continue
                    return base64.b64decode(inline['data']), mime
        raise ExecutionError('Gemini Omni не вернул видео-данные. Результат не был сохранён как успешный.')


