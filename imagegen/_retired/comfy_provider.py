"""Archived ComfyUI transport."""
import json
import urllib.parse
from uuid import uuid4
from imagegen.providers import JsonHTTP, ProviderError, ExecutionError, RejectedError

class ComfyProvider:
    def __init__(self, base):
        self.http = JsonHTTP(base, 30)

    def health(self):
        return JsonHTTP(self.http.base, 3).json('/system_stats')

    def models(self):
        info = self.http.json('/object_info')
        result = {'unet': [], 'clip': [], 'vae': [], 'nodes': list(info)}
        for key, classes, field in [('unet', ['UnetLoaderGGUF', 'UNETLoader'], 'unet_name'),
                                     ('clip', ['CLIPLoaderGGUF', 'CLIPLoader'], 'clip_name'),
                                     ('vae', ['VAELoader'], 'vae_name')]:
            for kind in classes:
                value = info.get(kind, {}).get('input', {}).get('required', {}).get(field, [[]])[0]
                if isinstance(value, list):
                    result[key].extend(value)
        return result

    def validate(self, graph):
        info = self.http.json('/object_info')
        for key, item in graph.items():
            kind = item['class_type']
            if kind not in info:
                raise ProviderError(f'В ComfyUI отсутствует node {kind}; требуется совместимая версия.')
            schema = info[kind].get('input', {})
            allowed = set(schema.get('required', {})) | set(schema.get('optional', {}))
            if not set(item['inputs']) <= allowed:
                raise ProviderError(f'Workflow {kind}: неизвестные входы {set(item["inputs"]) - allowed}.')
            for name, spec in info[kind].get('input', {}).get('required', {}).items():
                if name not in item['inputs']:
                    raise ProviderError(f'Workflow {kind}.{name}: обязательный вход отсутствует.')
                value = item['inputs'][name]
                if isinstance(spec[0], list) and not isinstance(value, list) and value not in spec[0]:
                    raise ProviderError(f'Workflow {kind}.{name}: значение {value} недоступно в backend.')

    def upload(self, data, filename):
        boundary = 'imagegen' + uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; '
                f'filename="{filename}"\r\nContent-Type: image/png\r\n\r\n').encode()
        body += data + f'\r\n--{boundary}--\r\n'.encode()
        result = json.loads(self.http.request('/upload/image', raw=body,
                            content_type='multipart/form-data; boundary=' + boundary))
        return (result.get('subfolder', '') + '/' + result['name']).lstrip('/')

    def submit(self, graph, generation_id):
        result = self.http.json('/prompt', {'prompt': graph, 'client_id': generation_id,
                               'extra_data': {'imagegen_id': generation_id}})
        if 'prompt_id' not in result:
            raise RejectedError('ComfyUI отклонил workflow: ' + json.dumps(result))
        return result['prompt_id']

    def status(self, prompt_id):
        history = self.http.json('/history/' + urllib.parse.quote(prompt_id))
        if prompt_id in history:
            result = history[prompt_id]
            if result.get('status', {}).get('status_str') == 'error':
                raise ExecutionError('Ошибка ComfyUI: ' + json.dumps(result.get('status'), ensure_ascii=False))
            images = result.get('outputs', {}).get('12', {}).get('images', [])
            if images:
                return {'state': 'succeeded', 'image': images[0]}
            if result.get('status', {}).get('completed'):
                raise ExecutionError('ComfyUI завершил работу без ожидаемого SaveImage output.')
        queue = self.http.json('/queue')
        for state, key in [('running', 'queue_running'), ('queued', 'queue_pending')]:
            if any(row[1] == prompt_id for row in queue.get(key, [])):
                return {'state': state}
        return {'state': 'missing'}

    def reconcile(self, generation_id):
        history = self.http.json('/history')
        queue = self.http.json('/queue')
        candidates = list(history.values())
        for row in queue.get('queue_running', []) + queue.get('queue_pending', []):
            candidates.append({'prompt': row})
        matches = []
        for item in candidates:
            prompt = item.get('prompt', [])
            if len(prompt) > 3 and prompt[3].get('imagegen_id') == generation_id:
                matches.append(prompt[1])
        matches = list(dict.fromkeys(matches))
        if len(matches) > 1:
            raise ProviderError('Найдено несколько provider jobs для одной попытки. Нужна проверка ComfyUI.')
        return matches[0] if matches else None

    def cancel(self, prompt_id):
        queue = self.http.json('/queue')
        if any(row[1] == prompt_id for row in queue.get('queue_pending', [])):
            self.http.json('/queue', {'delete': [prompt_id]})
        if any(row[1] == prompt_id for row in queue.get('queue_running', [])):
            self.http.request('/interrupt', {})

    def fetch(self, image):
        return self.http.request('/view?' + urllib.parse.urlencode(image))
