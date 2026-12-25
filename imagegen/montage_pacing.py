"""Pacing and conservative edit decisions for narration-driven montage."""
from bisect import bisect_right
import re

from .domain import DomainError
from .montage_media import camera_plan

MIN_SHOT_MS = 2200
MAX_CUT_SHIFT_MS = 800
FLASH_MS = 500
GENERIC_PLACE = re.compile(r'^(?:обстановка|место действия|сцена|unspecified|setting)', re.I)
_PARAGRAPH = re.compile(r'\n\s*\n')
_CHANGE = re.compile(r'\b(?:затем|спустя|позднее|впервые|однажды|на следующий день|в \d{3,4} году|'
                     r'afterwards|later|subsequently|the following day)\b', re.I)


def protected(clip, doc):
    return (clip.get('timing_locked') or clip.get('manual_timing') or clip.get('footage_overlay')
            or clip.get('source_kind') == 'footage'
            or any(t.get('clip_id') == clip['edit_clip_id'] for t in doc.get('titles', [])))


def _same_context(first, second, paragraph_edges):
    a, b = first['data'], second['data']
    anchors = ('time_layer', 'visual_time_layer')
    if any(a.get(k) and b.get(k) and a[k] != b[k] for k in anchors):
        return False
    if a.get('event_id') and b.get('event_id'):
        return a['event_id'] == b['event_id']
    left, right = (a.get('location_ref') or a.get('location') or '',
                   b.get('location_ref') or b.get('location') or '')
    left, right = ('' if GENERIC_PLACE.match(x) else x for x in (left, right))
    if left and right and left != right:
        return False
    cast_a, cast_b = set(a.get('characters') or ()), set(b.get('characters') or ())
    if cast_a and cast_b and not cast_a.intersection(cast_b):
        return False
    if _CHANGE.search(second['span']['quote'][:100]):
        return False
    first_at = bisect_right(paragraph_edges, first['span']['end'] - 1)
    next_at = bisect_right(paragraph_edges, second['span']['start'])
    return first_at == next_at


def smooth_phrase_cuts(doc, active, spans, bounds, story, scenes):
    """Group short compatible quotes, retaining the better neighboring image."""
    edges = [match.end() for match in _PARAGRAPH.finditer(story)]
    rows = [{'clip': c, 'span': span, 'start': bounds[i], 'end': bounds[i+1],
             'data': scenes.get(c.get('scene_id'), {}).get('data', {})}
            for i, (c, span) in enumerate(zip(active, spans))]
    removed, conflicts, shifted = [], [], 0
    minimum = min(MIN_SHOT_MS, bounds[-1]) if bounds else MIN_SHOT_MS

    def duration(row):
        return row['end'] - row['start']

    def can_join(left, right):
        return not (protected(left['clip'], doc) or protected(right['clip'], doc)) and _same_context(left, right, edges)

    i = 0
    while len(rows) > 1 and i < len(rows):
        row = rows[i]
        if duration(row) >= minimum - .01:
            i += 1
            continue
        left, right = rows[i-1] if i else None, rows[i+1] if i+1 < len(rows) else None
        neighbors = []
        if left and can_join(left,row):
            neighbors.append((i-1,left))
        if right and can_join(row,right):
            neighbors.append((i+1,right))
        if neighbors:
            _, winner = max(neighbors, key=lambda pair: (duration(pair[1]) >= minimum,
                            pair[1]['clip'].get('media_type') == 'video', duration(pair[1])))
            a, b = min(winner['span']['start'], row['span']['start']), max(winner['span']['end'], row['span']['end'])
            winner.update(span={'start':a,'end':b,'quote':story[a:b]},
                          start=min(winner['start'],row['start']),end=max(winner['end'],row['end']))
            row['clip']['excluded'] = True
            removed.append({'clip_id':row['clip']['edit_clip_id'],
                            'reason':'Короткая фраза объединена с соседним планом того же эпизода.',
                            'quote':row['span']['quote']})
            rows.pop(i)
            i = max(0,i-1)
            continue

        # Modest cut lead/lag preserves an otherwise distinct event. Larger
        # disagreements require review rather than attaching an unrelated shot.
        need = minimum - duration(row)
        if not protected(row['clip'], doc):
            available_left = min(MAX_CUT_SHIFT_MS, max(0, duration(left)-minimum)) if left and not protected(left['clip'],doc) else 0
            available_right = min(MAX_CUT_SHIFT_MS, max(0, duration(right)-minimum)) if right and not protected(right['clip'],doc) else 0
            if available_left + available_right >= need - .01:
                from_right = min(available_right,need)
                from_left = need-from_right
                if from_right and right:
                    row['end'] += from_right
                    right['start'] += from_right
                if from_left and left:
                    row['start'] -= from_left
                    left['end'] -= from_left
                shifted += 1
                i += 1
                continue
        i += 1

    # A shot still shorter than the minimum is kept as a short shot: its time
    # is exact, so it is reported, not a reason to refuse the whole fit. Only
    # a flash too short to read is joined to its longer neighbor.
    i = 0
    while len(rows) > 1 and i < len(rows):
        row = rows[i]
        if duration(row) >= FLASH_MS or protected(row['clip'], doc):
            i += 1
            continue
        options = [(j, rows[j]) for j in (i-1, i+1) if 0 <= j < len(rows) and not protected(rows[j]['clip'], doc)]
        if not options:
            i += 1
            continue
        _, winner = max(options, key=lambda pair: duration(pair[1]))
        a, b = min(winner['span']['start'], row['span']['start']), max(winner['span']['end'], row['span']['end'])
        winner.update(span={'start':a,'end':b,'quote':story[a:b]},
                      start=min(winner['start'],row['start']),end=max(winner['end'],row['end']))
        row['clip']['excluded'] = True
        removed.append({'clip_id':row['clip']['edit_clip_id'],
                        'reason':'Слишком короткая фраза присоединена к соседнему плану.',
                        'quote':row['span']['quote']})
        rows.pop(i)
    for row in rows:
        if duration(row) < minimum - .01:
            conflicts.append({'code':'short_story_cut','clip_id':row['clip']['edit_clip_id'],
                              'message':'Короткий отдельный план оставлен: '+str(round(duration(row)/1000,1))+' с.'})
    return ([r['clip'] for r in rows], [r['span'] for r in rows],
            [r['start'] for r in rows]+[bounds[-1]], removed, shifted, conflicts)


def animate_stills(service, pid, proposal):
    """Use the actual source dimensions and animate the held video frame in place."""
    from .montage_voice_fit import source_signature

    doc = proposal['document']
    added = 0
    # A profile made from a channel says how its stills move, or that they stand still.
    from .style_study.profile import camera_presets, montage
    moves = montage(service, service.project(pid))['moves']
    presets = camera_presets(moves) or ['gentle_push_in', 'gentle_pull_back']
    still = moves is not None and not camera_presets(moves) and 'нет' in moves
    for index, base in enumerate(doc['clips']):
        if base.get('excluded') or base.get('timing_locked') or base.get('manual_timing'):
            continue
        for clip in (base, base.get('footage_overlay') or {}):
            if not clip or clip.get('enabled') is False:
                continue
            if clip.get('media_type') == 'image':
                if still:
                    continue
                asset_id = clip.get('source_image_asset_id')
                if (not asset_id or clip.get('camera_motion') or clip.get('foreground_effect')
                        or clip.get('science_atlas')):
                    continue
                try:
                    asset = service.asset(asset_id)
                except DomainError:
                    continue
                if asset['project_id'] == pid and min(asset.get('width') or 0,asset.get('height') or 0) >= 64:
                    preset = presets[index % len(presets)]
                    clip['camera_motion'] = camera_plan(asset['width'],asset['height'],preset)
                    added += 1
            elif clip.get('hold_last_ms',0) >= 300 and not clip.get('freeze_motion'):
                clip['freeze_motion'] = 'gentle_push_in'
                added += 1
    if doc.get('voice_fit'):
        doc['voice_fit']['source_hash'] = source_signature(doc)
    if added and 'timeline' in proposal:
        from .editing import normalize
        proposal['timeline'] = normalize(doc)
    proposal['motion_count'] = added
    return proposal


def freeze_scale(clip, time_ms):
    hold = clip.get('hold_last_ms',0)
    if not hold or clip.get('freeze_motion') != 'gentle_push_in':
        return 1
    end = clip['start_ms'] + clip['base_duration_ms']
    phase = max(0,min(1,(time_ms - end + hold) / hold))
    return 1 + .08 * phase * phase * (3 - 2 * phase)
