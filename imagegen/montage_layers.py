"""A generated segment remains the base; selected footage is an optional cover."""
import copy
import json
from .domain import DomainError

def duration_ms(clip):
    return (clip['trim_out_ms']-clip['trim_in_ms'])/clip.get('playback_rate',1)+clip.get('hold_last_ms',0)

def fit_overlay_trim(clip, base, media_duration):
    end = clip['trim_in_ms'] + (duration_ms(base) - clip.get('hold_last_ms', 0)) * clip.get('playback_rate', 1)
    # Segment selection rounds timecodes while the media probe uses exact timestamps.
    if media_duration is not None and 0 < end - media_duration <= .01:
        clip['trim_in_ms'] = max(0, clip['trim_in_ms'] - (end - media_duration))
        end = media_duration
    clip['trim_out_ms'] = end


def effective_clip(base):
    layer=base.get('footage_overlay')
    if not layer or not layer.get('enabled',True) or 'overlay_start_ms' in layer:return copy.deepcopy(base)
    clip=copy.deepcopy(layer)
    clip['edit_clip_id']=base['edit_clip_id'];clip['excluded']=base.get('excluded',False)
    clip['narration_origin_clip_id']=base.get('narration_origin_clip_id',base['edit_clip_id'])
    if base.get('documentary_title'):clip['documentary_title']=copy.deepcopy(base['documentary_title'])
    fit_overlay_trim(clip, base, clip.get('source_duration_ms'))
    clip['footage_overlay']=copy.deepcopy(layer)
    return clip

def overlay_slots(clips, duration, muted=False):
    slots = []
    for base in clips:
        layer = base.get('footage_overlay') or {}
        if 'overlay_start_ms' not in layer:
            continue
        start = layer['overlay_start_ms']
        end = min(duration, start + duration_ms(layer))
        if end <= start:
            continue
        slots.append({**copy.deepcopy(layer), 'owner_clip_id':base['edit_clip_id'],
                      'edit_clip_id':'overlay:'+base['edit_clip_id'], 'start_ms':start,
                      'end_ms':end, 'base_duration_ms':duration_ms(layer), 'duration_ms':end-start,
                      'in_ms':0, 'out_ms':0, 'out_kind':'cut',
                      'muted':muted or layer.get('muted',True)})
    return sorted(slots, key=lambda clip: clip['start_ms'])


def card_geometry(size, source_size, position=None, card_scale=1):
    width, height = size
    source_width, source_height = source_size
    pad = max(4, round(height * .017))
    scale = min((width * .34 * card_scale - 2 * pad) / source_width,
                (height * min(.94, .76 * card_scale) - 2 * pad) / source_height)
    w, h = max(1,round(source_width * scale)), max(1,round(source_height * scale))
    free_x, free_y = max(0, width - w - 2 * pad), max(0, height - h - 2 * pad)
    if position is not None:
        return round(free_x * position['x']), round(free_y * position['y']), w, h, pad
    return max(0, free_x - round(width * .055)), min(free_y, round(height * .09)), w, h, pad


def card_alpha(clip, time_ms):
    fade = min(220, clip['duration_ms'] / 3)
    return min(1, (time_ms - clip['start_ms']) / fade, (clip['end_ms'] - time_ms) / fade)


def generated_base(service,pid,clips,cover):
    """Recover the saved original, including its old animation and framing."""
    origin=cover.get('narration_origin_clip_id',clips[0].get('narration_origin_clip_id',clips[0]['edit_clip_id']))
    base=next((copy.deepcopy(c) for c in clips if c.get('source_kind','scene')=='scene' and len(clips)==1),None)
    if base is None:
        rows=service.db.all('SELECT target_document_json FROM media_match_proposals WHERE project_id=? ORDER BY created_at',(pid,))
        for row in rows:
            metadata=json.loads(row['target_document_json'] or '{}')
            candidates=[r['orig_clip'] for r in metadata.get('split_records',[]) if r.get('orig_clip')]
            candidates+=metadata.get('backup_doc',{}).get('clips',[])
            base=next((copy.deepcopy(c) for c in candidates if c.get('source_kind','scene')=='scene' and c.get('narration_origin_clip_id',c['edit_clip_id'])==origin),None)
            if base is not None:break
    if base is None:return None
    base.pop('footage_overlay',None)
    span=sum(duration_ms(c) for c in clips)
    if abs(duration_ms(base)-span)>.01:
        if base.get('media_type')!='image':return None
        base['trim_out_ms']=base['trim_in_ms']+span;base['hold_last_ms']=0;base['playback_rate']=1
    base['edit_clip_id']=cover['edit_clip_id'];base['narration_origin_clip_id']=origin
    overlay=copy.deepcopy(cover);overlay.pop('footage_overlay',None);overlay['enabled']=True
    overlay['origin_scene_id']=base['scene_id'];overlay['edit_clip_id']=base['edit_clip_id']
    base['footage_overlay']=overlay
    return base

def validate_layers(editing,pid,document):
    for base in document['clips']:
        layer=base.get('footage_overlay')
        if layer is None:continue
        if not isinstance(layer,dict) or 'footage_overlay' in layer or base.get('source_kind','scene')!='scene' or layer.get('source_kind')!='footage':
            raise DomainError('Недопустимый слой футажа.')
        if type(layer.get('enabled',True)) is not bool:raise DomainError('Недопустимое состояние слоя футажа.')
        enabled=layer.get('enabled',True);checked=copy.deepcopy(layer);checked.pop('enabled',None)
        checked['edit_clip_id']=base['edit_clip_id'];checked['excluded']=False
        media_duration = editing.media(pid, checked.get('source_video_asset_id'), 'video') if checked.get('media_type') == 'video' else None
        if 'overlay_start_ms' in checked:
            from .editing import number
            number(checked['overlay_start_ms'])
            mode = checked.get('overlay_mode', 'full')
            if mode not in ('full','card') or (mode == 'card' and checked.get('media_type') != 'image'):
                raise DomainError('Недопустимый формат вставки.')
            checked['overlay_mode'] = mode
            if 'card_scale' in checked:
                if checked.get('media_type') != 'image':
                    raise DomainError('Масштаб применяется к фотоплашке.')
                checked['card_scale'] = number(checked['card_scale'], .5, 2)
            if 'card_position' in checked:
                position = checked['card_position']
                if not isinstance(position, dict) or set(position) != {'x','y'} or checked.get('media_type') != 'image':
                    raise DomainError('Недопустимое положение плашки.')
                checked['card_position'] = {axis:number(position[axis], 0, 1) for axis in ('x','y')}
        elif 'overlay_mode' in checked:
            raise DomainError('У плашки должно быть собственное время начала.')
        else:
            fit_overlay_trim(checked, base, media_duration)
        probe=editing.validate(pid,{'schema_version':1,'clips':[checked],'transitions':[],'audio_tracks':[],'source_audio':False})
        base['footage_overlay']={**probe['clips'][0],'enabled':enabled}

def migrate_layers(service,pid,document):
    result=copy.deepcopy(document);count=0
    for i,clip in enumerate(result['clips']):
        if clip.get('source_kind')!='footage' or not clip.get('origin_scene_id') or clip.get('footage_overlay'):continue
        restored=generated_base(service,pid,[clip],clip)
        if restored is not None:result['clips'][i]=restored;count+=1
    if count and result.get('voice_fit'):
        from .montage_voice_fit import source_signature
        result['voice_fit']['source_hash']=source_signature(result)
    return result,count
