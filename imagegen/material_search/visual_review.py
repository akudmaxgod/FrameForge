"""Opt-in visual verification for already cached material previews."""
import base64
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image

UNVERIFIED = {'semantic_status':'needs_review','status_label':'не проверено визуально',
              'reason':'Визуальная проверка не выполнялась.'}


def gemini_verdict(key, image, requirement):
    image.thumbnail((768,768))
    with io.BytesIO() as stream:
        image.convert('RGB').save(stream,format='JPEG',quality=82)
        payload = base64.b64encode(stream.getvalue()).decode('ascii')
    text = json.dumps({k:str(requirement[k])[:1000] for k in
                       ('quote','narration','description','query') if k in requirement}, ensure_ascii=False)
    if not text or text == '{}':
        return dict(UNVERIFIED)
    request = Request('https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent',
                      data=json.dumps({'contents':[{'parts':[
                          {'text':'Проверь соответствие видимого кадра описанию '+text+
                           '. Верни JSON со status matched, rejected или needs_review и коротким reason. При сомнениях needs_review.'},
                          {'inlineData':{'mimeType':'image/jpeg','data':payload}}]}],
                          'generationConfig':{'responseMimeType':'application/json'}}).encode(),
                      headers={'Content-Type':'application/json','x-goog-api-key':key})
    with urlopen(request,timeout=25) as response:
        content = json.loads(response.read(65536))
    result = json.loads(content['candidates'][0]['content']['parts'][0]['text'])
    status = result['status']
    if status not in ('matched','rejected','needs_review'):
        return dict(UNVERIFIED)
    return {'semantic_status':status,'reason':str(result.get('reason',''))[:500],
            'status_label':{'matched':'проверено Gemini','rejected':'отклонено Gemini','needs_review':'нужна проверка'}[status]}


def check_candidate(service, candidate, requirement):
    settings = service.settings()
    key = settings.get('google_api_key')
    if settings.get('gemini_visual_review') is not True or not key:
        return dict(UNVERIFIED)
    if candidate.get('provider') != 'local_library':
        return dict(UNVERIFIED)
    item = service.db.one('SELECT project_id,thumbnail_path,file_path,media_type FROM media_library_items WHERE id=?',
                          (str(candidate.get('external_id') or ''),))
    if not item or item['project_id'] != requirement.get('project_id'):
        return dict(UNVERIFIED)
    relative = item.get('thumbnail_path') or (item.get('file_path') if item.get('media_type') in ('image','photo') else '')
    if not relative:
        return dict(UNVERIFIED)
    base = Path(service.root).resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        return dict(UNVERIFIED)
    try:
        with Image.open(path) as image:
            return gemini_verdict(key,image,requirement)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return {**UNVERIFIED,'reason':'Gemini не завершил визуальную проверку.'}
