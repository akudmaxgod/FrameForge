"""Export compatibility for previously generated voice-first projects."""
import copy
import json

from .db import uid
from .domain import DomainError


def saved_narration_edit(service, pid):
    """Rebuild an old edit from an already saved narration timeline."""
    project = service.project(pid)
    metadata = project['analysis_metadata']
    if isinstance(metadata, str): metadata = json.loads(metadata)
    timeline = metadata.get('narration_timeline')
    if not timeline:
        raise DomainError('Сначала подготовьте план по озвучке.', 409)
    edit = service.editing.get(pid)
    document = copy.deepcopy(edit['document'])
    old_clips = document['clips']
    ordered_ids = [f['scene_id'] for f in timeline['frames']]
    if (any(c.get('excluded') or c.get('source_kind', 'scene') != 'scene' for c in old_clips)
            or len({c['scene_id'] for c in old_clips}) != len(old_clips)
            or any(c['scene_id'] not in ordered_ids for c in old_clips)
            or [ordered_ids.index(c['scene_id']) for c in old_clips] != sorted(ordered_ids.index(c['scene_id']) for c in old_clips)
            or any(t.get('kind', 'cut') != 'cut' for t in document['transitions'])):
        raise DomainError('В монтаже есть ручной порядок, исключения, футажи или переходы. Сохранённый монтаж не заменён.', 409)
    by_scene = {c['scene_id']: c for c in old_clips}
    document['clips'] = []
    document['transitions'] = []
    for frame in timeline['frames']:
        scene = service.scene(frame['scene_id'])
        if not scene['video_asset_id']:
            raise DomainError('Не все сцены анимированы. Озвучка сохранена полностью.', 409)
        source = service.editing.media(pid, scene['video_asset_id'], 'video')
        wanted = frame['timing']['duration']*1000
        clip = copy.deepcopy(by_scene.get(scene['id']) or {})
        trim_in = clip.get('trim_in_ms', 0)
        trim_out = clip.get('trim_out_ms', min(source, wanted))
        if clip and clip.get('source_video_asset_id') != scene['video_asset_id']:
            raise DomainError('Источник сохранённого клипа изменился. Монтаж не заменён.', 409)
        used = trim_out-trim_in
        image = service.db.one('SELECT asset_id FROM generations WHERE id=?', (scene['active_generation_id'],))['asset_id']
        document['clips'].append({**clip, 'edit_clip_id': clip.get('edit_clip_id') or uid(), 'scene_id': scene['id'], 'source_scene_revision': scene['current_revision'],
            'source_video_asset_id': scene['video_asset_id'], 'source_image_asset_id': image,
            'trim_in_ms': trim_in, 'trim_out_ms': trim_out, 'playback_rate': used/wanted, 'muted': True, 'volume': clip.get('volume', 1), 'excluded': False})
    document = service.editing.validate(pid, document)
    from .editing import normalize
    if abs(normalize(document)['duration_ms']-timeline['duration']*1000) > .1:
        raise DomainError('Длительность монтажа не совпадает с озвучкой.', 409)
    if document == edit['document']:
        return edit
    return service.editing.save(pid, {'expected_revision': edit['revision'], 'document': document})
