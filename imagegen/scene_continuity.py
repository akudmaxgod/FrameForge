"""Share one approved visual anchor across explicitly grouped story shots."""
import json
import re

from .db import dump, now
from .domain import DomainError, required_text


def pin(service, project_id, request):
    service.project(project_id)
    ids, revisions = request.get('scene_ids'), request.get('revisions')
    if (not isinstance(ids,list) or not 1 <= len(ids) <= 100
            or not all(isinstance(item,str) for item in ids) or len(set(ids)) != len(ids)
            or not isinstance(revisions,dict)):
        raise DomainError('Выберите от 1 до 100 кадров одного эпизода.')
    label = required_text(request.get('subject'), 'Что сохранить между кадрами', 180)
    directions = request.get('directions', {})
    if not isinstance(directions,dict) or set(directions)-set(ids) or any(
            not isinstance(text,str) or len(text)>220 for text in directions.values()):
        raise DomainError('Уточнения ракурса должны относиться к выбранным кадрам.')

    with service.db.transaction() as conn:
        origin = conn.execute(
            """SELECT s.id,s.position,g.asset_id FROM generations g JOIN scenes s
               ON s.id=g.scene_id AND s.active_generation_id=g.id
               JOIN assets a ON a.id=g.asset_id AND a.project_id=s.project_id
               WHERE g.id=? AND s.project_id=? AND g.state='succeeded' AND g.purpose='scene'""",
            (request.get('generation_id'),project_id)).fetchone()
        if not origin:
            raise DomainError('Выберите текущий готовый вариант кадра из этого проекта.',409)
        changed=[]
        for sid in ids:
            row=conn.execute("""SELECT s.current_revision,r.data FROM scenes s JOIN scene_revisions r
                ON r.scene_id=s.id AND r.revision=s.current_revision WHERE s.id=? AND s.project_id=?""",
                (sid,project_id)).fetchone()
            if not row or row['current_revision'] != revisions.get(sid):
                raise DomainError('Кадры изменились. Обновите страницу.',409)
            if sid == origin['id']:
                continue
            data=json.loads(row['data'])
            value={'asset_id':origin['asset_id'],'origin_position':origin['position'],
                   'subject':label,'direction':directions.get(sid,'').strip()}
            if data.get('scene_continuity_reference')==value:
                continue
            if conn.execute("""SELECT 1 FROM generations WHERE scene_id=? AND cancel_requested=0
                AND state IN ('queued','preparing','submitted','running','saving','reconciling') LIMIT 1""",(sid,)).fetchone():
                raise DomainError('Сначала дождитесь окончания генерации выбранных кадров.',409)
            data['scene_continuity_reference']=value
            revision=row['current_revision']+1
            conn.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)',(sid,revision,dump(data),now()))
            conn.execute('UPDATE scenes SET current_revision=? WHERE id=?',(revision,sid))
            changed.append(sid)
        if changed:
            service.db.event(conn,project_id,'scene_continuity_pinned',{'scene_ids':changed,'origin_scene_id':origin['id']})
        return {'changed_scene_ids':changed,'origin_position':origin['position']}


def instruction(scene):
    anchor=scene.get('scene_continuity_reference')
    if not anchor:
        return ''
    direction=anchor.get('direction')
    return (f"EPISODE REFERENCE: Preserve the same {anchor['subject']} from the attached image. "
            "Keep its shape, materials and spatial layout. Render a new shot of the current action. "
            "Use its specified viewpoint; do not copy the reference shot or carry its people into this frame. "
            "The current story decides its state, action and participants."
            + (f' Viewpoint for this shot: {direction}.' if direction else ''))


def attach(service, project, scene, references):
    anchor=scene.get('scene_continuity_reference')
    if not anchor:
        return
    asset=service.asset(anchor.get('asset_id'))
    if asset['project_id'] != project['id'] or not (service.root/asset['path']).is_file():
        raise DomainError('Общий эталон эпизода недоступен.',409)
    if all(ref['asset_id']!=asset['id'] for ref in references):
        references.append({'asset_id':asset['id'],'role':'environment','scope':'episode_continuity',
                           'reference_id':asset['id'],'name':anchor['subject']})

# The partition can split one action into several narration frames. Scene
# positions alone, shared actors and a generic setting are not episode proof.
_AUTOMATIC_RULE = (
    "PREVIOUS SHOT REFERENCE: keep the same recurring objects, architecture and spatial layout where visible. "
    "Show the current action and camera angle. Do not repeat the composition, pose, people or past object state."
)
_GENERIC_PLACE = {'', 'обстановка по исходному фрагменту', 'unspecified', 'unknown'}
_BREAK = re.compile(
    r'^\s*(?:спустя\b|через\s+(?:\d+|несколько|много|недел\w*|год\w*)\b|тем временем\b|'
    r'на следующее утро\b|на следующий день\b|в другом месте\b|в другой части\b|'
    r'перенес[её]мся\b|верн[её]мся\b|годы спустя\b|представим\b|допустим\b|'
    r'если бы\b|для строител\w+\b|(?:но\s+|а\s+)?в сериале\b|years later\b|meanwhile\b|'
    r'imagine\b|suppose\b|what if\b|the next (?:day|morning)\b|'
    r'in another (?:place|location)\b|elsewhere\b)', re.I)
_RECAP = re.compile(r'^\s*(?:так (?:устроен\w*|работа\w*|выгляд\w*)|this is how\b)',re.I)
_PARAGRAPH = re.compile(r'\n[ \t\r]*\n')


def _place(data):
    for key in ('location_ref', 'location'):
        value = str(data.get(key) or '').strip().casefold()
        if value not in _GENERIC_PLACE:
            return value
    return ''


def previous_shot(story, previous, current):
    """Derive a reference dependency from adjacent source-grounded shots."""
    if not previous or previous['position'] + 1 != current['position']:
        return None
    left,right=previous['data'],current['data']
    if right.get('scene_continuity_reference') or left.get('prompt_import') or right.get('prompt_import'):
        return None
    spans=[]
    for shot in (left,right):
        a,b=shot.get('source_start'),shot.get('source_end')
        quote=shot.get('source_quote')
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(story) or story[a:b] != quote):
            return None
        spans.append((a,b))
    if spans[0][1] > spans[1][0] or story[spans[0][1]:spans[1][0]].strip():
        return None
    if _BREAK.search(right['source_quote']) or _BREAK.search(left['source_quote']):
        return None
    for key in ('event_id','time_layer','visual_time_layer','time','period','source_status','subject_state'):
        if left.get(key) and right.get(key) and left[key] != right[key]:
            return None
    left_place,right_place=_place(left),_place(right)
    if left_place and right_place and left_place != right_place:
        return None
    if left.get('event_id') and left['event_id']==right.get('event_id'):
        return previous
    a,b=(item.get('storyboard_frame') or {} for item in (left,right))
    episode=a.get('semantic_episode')
    if (type(episode) is not int or episode < 1 or episode!=b.get('semantic_episode')
            or bool(a.get('reported_content'))!=bool(b.get('reported_content'))):
        return None
    gap=story[spans[0][1]:spans[1][0]]
    if _PARAGRAPH.search(gap) and not _RECAP.search(right['source_quote']):
        return None
    return previous


def chain_source(position):
    """Which shot of a chain gives its picture to the shot number `position` (from 0).

    Every shot after its neighbour made them wait in a line, one picture at a time. The second
    shot serves the next five, the last of those serves another five, and they are drawn together.
    """
    if position < 1:
        return None
    return 0 if position == 1 else 5 * ((position - 2) // 5) + 1


def picture_sources(story, scenes):
    """{scene id: the earlier shot of the same action whose picture it receives}."""
    sources, chain = {}, []
    for scene in sorted(scenes, key=lambda item: item['position']):
        if not chain or not previous_shot(story, chain[-1], scene):
            chain = []
        # A picture with somebody who is not here any more brings him along, even against a portrait.
        here = set(scene['data'].get('characters') or [])
        source = chain_source(len(chain))
        while source is not None and not set(chain[source]['data'].get('characters') or []) <= here:
            source = chain_source(source)
        if source is not None:
            sources[scene['id']] = chain[source]
        chain.append(scene)
    return sources


def automatic_manifest(prior, prompt, attached=0):
    """The earlier picture helps a frame, it is never a condition of it.

    Beside two pictures it would be the third: the bridge would load a glued sheet
    for it, and the frame would wait for its neighbour.
    """
    if not prior or not prompt or attached >= 2:
        return prompt,None
    from .flow_prompt_budget import BASE_BUDGET, pack, units
    packed=pack(_AUTOMATIC_RULE+'\n'+prompt)
    if units(packed) > BASE_BUDGET:
        return prompt,None
    return packed,{'scene_id':prior['id'],'revision':prior['current_revision'],'position':prior['position']}


def ready_reference(service, project_id, target_id, previous_id, revision, target_revision):
    project=service.project(project_id)
    target=service.scene(target_id)
    if target['project_id']!=project_id:
        raise DomainError('Кадр не принадлежит проекту.',404)
    previous=service.scene(previous_id)
    if previous['project_id']!=project_id or previous['position']>=target['position']:
        raise DomainError('Предыдущий кадр изменился. Обновите очередь.',409)
    between=[service.scene(row['id']) for row in service.db.all(
        'SELECT id FROM scenes WHERE project_id=? AND position>? AND position<? ORDER BY position',
        (project_id,previous['position'],target['position']))]
    chain=[previous,*between,target]
    if (str(target['current_revision'])!=target_revision or str(previous['current_revision'])!=revision
            or not all(previous_shot(project['story'],a,b) for a,b in zip(chain,chain[1:]))):
        raise DomainError('Связь между кадрами изменилась. Обновите очередь.',409)
    # During a scoped regeneration an old active image can still be selected.
    # Wait for the current job instead of propagating the old composition.
    asset=service.db.one("""SELECT a.id,a.path FROM scenes s
        JOIN generations g ON g.id=s.active_generation_id AND g.scene_id=s.id AND g.scene_revision=s.current_revision
        JOIN assets a ON a.id=g.asset_id AND a.project_id=s.project_id
        WHERE s.id=? AND s.project_id=? AND s.current_revision=? AND g.state='succeeded'
        AND NOT EXISTS (SELECT 1 FROM generations pending WHERE pending.scene_id=s.id
            AND pending.scene_revision=s.current_revision AND pending.cancel_requested=0
            AND pending.state IN ('queued','preparing','submitted','running','saving','reconciling'))""",
        (previous_id,project_id,previous['current_revision']))
    if not asset or not (service.root/asset['path']).is_file():
        return {'status':'waiting','position':previous['position']}
    return {'status':'ready','reference':{'id':asset['id'],'asset_id':asset['id'],'role':'environment',
        'type':'location','scope':'episode_continuity','name':f"Предыдущий кадр {previous['position']}",
        'url':'/api/assets/'+asset['id']}}


EPISODE_REFERENCE_RULE = (
    'Earlier compatible shot attachment: preserve the recognizable object or setting. '
    'Keep the current action, participants, time and object state. Use the specified new camera placement and crop. '
    'Do not copy the reference framing or background arrangement.'
)


def ready_episode_anchor(root, status, scene, facts, key):
    if (not status or not status['image_asset_id'] or status['image_revision'] != scene['current_revision']
            or not status['image_path'] or status['anchor_pending'] or status['image_state'] != 'succeeded'):
        return False
    from .domain import fingerprint
    from .episode_continuity import _counted, contradiction

    safe = status['episode_anchor'] == fingerprint(key)
    if not safe and key[0] == 'artifact':
        # Existing manually corrected object shots can seed the sequence if
        # their direction already specifies the exact object and count.
        direction = scene['data'].get('composition') or scene['data'].get('manual_prompt') or ''
        object_lemma = key[2].split(':', 1)[1]
        safe = (any(noun == object_lemma and count == key[3] for noun, count, _, _ in _counted(direction))
                and not contradiction({**scene['data'], 'episode_continuity': facts}, direction))
    return safe and (root / status['image_path']).is_file()


def _anchor_reference(position, asset):
    return {'id': asset, 'asset_id': asset, 'url': '/api/assets/' + asset, 'role': 'environment',
            'name': f'Кадр {position}', 'type': 'location', 'scope': 'episode_continuity',
            'automatic_previous_shot': True}


def episode_manifest(wire, references, previous, position, key):
    from .domain import fingerprint
    from .flow_prompt_budget import BASE_BUDGET, units

    prompt = wire['prompt']
    refs = list(references)
    extended = EPISODE_REFERENCE_RULE + '\n' + prompt
    optional_anchor = bool(key and len(refs) < 2 and units(extended) <= BASE_BUDGET)
    if (optional_anchor and previous and 0 < position - previous[0] <= 8
            and all(ref['asset_id'] != previous[1] for ref in refs)):
        refs.append(_anchor_reference(*previous))
        prompt = extended
    facts = wire['packet']
    fixed_assets = [ref['asset_id'] for ref in references]
    contract = {'version': facts['version'], 'prompt_hash': fingerprint([wire['prompt_hash'], fixed_assets]),
                'prompt_sha256': wire['prompt_sha256'],
                'optional_previous_shot': optional_anchor,
                'reference_asset_ids': [ref['asset_id'] for ref in refs],
                'source': facts['source'], 'narrative_subject': facts['narrative_subject'],
                'participants': facts['participants'], 'mentioned': facts['mentioned'],
                'depicted': facts['depicted'], 'status': facts['status'], 'place': facts['place'],
                'era': facts['era'], 'artifact': facts['artifact'], 'issues': facts['issues']}
    return prompt, refs, contract


def _find_episode_anchor(service, scene, *, asset=None):
    from .episode_continuity import reference_key

    facts = service.flow_continuity_item(scene)
    key = reference_key(facts, scene['data'])
    if not key:
        return None
    rows = service.db.all("""SELECT s.id, s.position, s.current_revision, r.data, a.path AS image_path,
                    a.id AS image_asset_id, g.state AS image_state, g.scene_revision AS image_revision,
                    CASE WHEN json_valid(g.snapshot) THEN json_extract(g.snapshot,'$.flow_episode_anchor') END AS episode_anchor,
                    EXISTS(SELECT 1 FROM generations pending WHERE pending.scene_id=s.id
                        AND pending.scene_revision=s.current_revision AND pending.cancel_requested=0
                        AND pending.state IN ('queued','preparing','submitted','running','saving','reconciling')) AS anchor_pending
                FROM scenes s JOIN generations g ON s.active_generation_id=g.id AND g.scene_id=s.id
                JOIN assets a ON g.asset_id=a.id AND a.project_id=s.project_id
                JOIN scene_revisions r ON r.scene_id=s.id AND r.revision=s.current_revision
                WHERE s.project_id=? AND s.position<? AND s.position>=? AND (? IS NULL OR a.id=?)
                ORDER BY s.position DESC""",
                (scene['project_id'], scene['position'], scene['position'] - 8, asset, asset))
    # The target already initialized the current cached project above.
    origins = service.flow_episode_facts(scene['project_id'])
    for row in rows:
        origin = {**row, 'data': json.loads(row['data'])}
        origin_facts = origins.get(row['id'])
        if (reference_key(origin_facts, origin['data']) == key
                and ready_episode_anchor(service.root, row, origin, origin_facts, key)):
            return _anchor_reference(row['position'], row['image_asset_id'])
    return None


def optional_reference(service, project_id, target_id, target_revision):
    target = service.scene(target_id)
    if target['project_id'] != project_id:
        raise DomainError('Кадр не принадлежит проекту.', 404)
    if str(target['current_revision']) != target_revision:
        raise DomainError('Кадр изменился. Обновите очередь.', 409)
    reference = _find_episode_anchor(service, target)
    if not reference:
        return {'status': 'unavailable'}
    return {'status': 'ready', 'reference': reference, 'prefix': EPISODE_REFERENCE_RULE + '\n'}


def check_episode_manifest(service, scene, prompt, asset_ids):
    """Accept bridge transport wrappers around the exact locally compiled instruction."""
    item = service.flow_continuity_item(scene, render=True)
    if not item or not item.get('continuity_contract'):
        return 'Раскадровка изменилась. Обновите манифест Flow.'
    if not item['ready_for_flow']:
        return item.get('flow_error') or 'Условия кадра требуют уточнения.'
    from .flow_prompt_budget import PROVIDER_LIMIT, units
    from .generation_scene import RETRY
    if not isinstance(prompt, str) or units(prompt) > PROVIDER_LIMIT:
        return 'Конечный промпт превышает лимит Flow.'
    composite = 'Ignore the composite grid and labels. Use each individual reference for its stated role. Render one continuous camera view.\n'
    composition_retry = ('One continuous full-bleed 16:9 camera view of one moment. '
                         'Put all requested subjects in the same physical space. '
                         'No panels, split screen, collage, borders or captions.\n')
    actual = prompt.removeprefix(composition_retry).removeprefix(composite).removesuffix(RETRY)
    expected = item['flow_prompt'].removeprefix(EPISODE_REFERENCE_RULE + '\n')
    used_previous = actual.startswith(EPISODE_REFERENCE_RULE + '\n')
    if actual.removeprefix(EPISODE_REFERENCE_RULE + '\n') != expected:
        return 'Конечный промпт Flow изменил условия эпизода.'
    # Older v1 bridges do not send selected attachment IDs. Validate the
    # canonical files but keep their existing prompt transport compatible.
    legacy = asset_ids is None
    if (not legacy and (not isinstance(asset_ids, list) or not all(isinstance(asset, str) for asset in asset_ids)
            or len(set(asset_ids)) != len(asset_ids))):
        return 'Вложения задания Flow не совпадают с условиями кадра.'
    required = {ref['asset_id'] for ref in item['references'] if not ref.get('automatic_previous_shot')}
    extras = set(asset_ids or ()) - required
    if not legacy and (not required.issubset(asset_ids) or len(extras) != int(used_previous)):
        return 'Вложения задания Flow не совпадают с условиями кадра.'
    if required:
        slots = ','.join('?' for _ in required)
        attachments = service.db.all(f'SELECT id,path FROM assets WHERE project_id=? AND id IN ({slots})',
                                     (scene['project_id'], *sorted(required)))
        if len(attachments) != len(required) or any(not (service.root / ref['path']).is_file() for ref in attachments):
            return 'Один из закреплённых эталонов кадра недоступен. Обновите эталон или манифест.'
    if used_previous and not legacy:
        if not item['continuity_contract']['optional_previous_shot'] or not _find_episode_anchor(
                service, scene, asset=next(iter(extras))):
            return 'Предыдущий эталон больше не подходит к этому эпизоду.'
    return None
