"""Deterministic contextual coverage for every camera profile.

Panorama was the first; Cinema, Portrait and Dynamic used to run through a fixed
circle of shots without looking at the story. Each profile keeps its own character
(PROFILES), the shot itself follows the event and the neighbouring frames.

This is a framing planner, not a semantic rewrite or a visual quality evaluator.
It reads existing source/approved-action cues and previous coverage, never adds
story facts, participants, objects, symptoms, or locations. Plans live only in
generation snapshots; source scene revisions remain immutable.
"""
import hashlib
import json
import re

VERSION = 'panorama-camera/2'
SHOTS = {
    'extreme_wide': 'extreme wide establishing shot',
    'wide': 'wide environmental shot',
    'medium': 'contextual medium shot',
    'over_shoulder': 'over-the-shoulder two-person shot',
    'close': 'close-up reaction shot',
    'detail': 'close-up of the source-described action detail',
    'medium_close': 'medium close-up',
    'extreme_close': 'extreme close-up of one source-described detail',
}
ANGLES = {
    'eye_three_quarter': 'eye-level three-quarter view',
    'side': 'side-on eye-level view',
    'high': 'elevated oblique view',
    'low': 'restrained low oblique view',
    'dutch': 'subtle Dutch angle as a restrained accent',
}
PLACEMENTS = {'depth': 'foreground depth and layered setting',
              'thirds': 'off-centre, space toward action',
              'relationship': 'clear existing participant positions'}
WIDE = frozenset({'extreme_wide', 'wide'})
PATTERNS = {
    'detail': re.compile(r'\b(?:сып\w*|припухл\w*|от[её]к\w*|шрам\w*|кольц\w*|рукоят\w*|'
                         r'rash|swelling|scar|hilt|ring)\b|(?:переда\w*|вруча\w*|дарит|показыва\w*|'
                         r'читает|осматрива\w*|hands?\s+over|gives?|examines?|reads?)\b.{0,70}'
                         r'\b(?:меч\w*|письм\w*|книг\w*|кинжал\w*|рук\w*|sword|letter|book|dagger|hand)\b', re.I),
    'action': re.compile(r'\b(?:беж\w*|броса\w*|атаку\w*|сража\w*|спас\w*|отступ\w*|'
                         r'плыв\w*|летит|поднима\w*|спуска\w*|едет|ид[её]т|входит|выходит|'
                         r'схватк\w*|бой|битв\w*|runs?|running|attack\w*|fight\w*|escap\w*|'
                         r'ride\w*|riding|climb\w*|sail\w*|flies|flying|walk\w*|enter\w*|leaves)\b', re.I),
    'dialogue': re.compile(r'\b(?:говор\w*|рассказ\w*|объясня\w*|убежда\w*|предлага\w*|'
                           r'обсужда\w*|спор(?:ят|ит|ил\w*)|шепч\w*|бесед\w*|спрашива\w*|отвеча\w*|разговор\w*|talk\w*|speak\w*|'
                           r'tells?|asks?|answers?|discuss\w*|offers?|persuad\w*)\b', re.I),
    'reaction': re.compile(r'\b(?:удив\w*|испуга\w*|плачет|улыба\w*|осозна\w*|'
                           r'потряс\w*|смотрит|surpris\w*|frighten\w*|cries|smil\w*|'
                           r'realiz\w*|shocked|watches)\b', re.I),
    'landscape': re.compile(r'\b(?:пейзаж\w*|ландшафт\w*|долин\w*|побереж\w*|горизонт\w*|'
                            r'флот\w*|город\w*|крепост\w*|замок|замка|горы|водопад\w*|гейзер\w*|'
                            r'landscape|valley|coast\w*|horizon|fleet|city|castle|mountains?|waterfall|geyser)\b', re.I),
    'crowd': re.compile(r'\b(?:арм\w*|войск\w*|толп\w*|стад\w*|отряд\w*|'
                        r'army|armies|troops|crowd|herd|formation)\b', re.I),
}


# What the description of each camera promises, as weights of a shot for a kind of event.
PROFILES = {
    'cinema': {
        'wide': {'slow': .5, 'steady': .42, 'fast': .34}, 'mix': 3,
        'context': {'medium': 6, 'wide': 6, 'medium_close': 5, 'over_shoulder': 5, 'extreme_wide': 3, 'close': 3},
        'landscape': {'extreme_wide': 9, 'wide': 7, 'medium': 2},
        'crowd': {'wide': 8, 'extreme_wide': 5, 'medium': 5},
        'action': {'medium': 6, 'wide': 6, 'medium_close': 3, 'extreme_wide': 2},
        'dialogue': {'over_shoulder': 8, 'medium': 6, 'medium_close': 6, 'close': 4},
        'reaction': {'close': 8, 'medium_close': 7, 'medium': 3},
        'detail': {'detail': 12, 'extreme_close': 7, 'medium': 5}},
    'portrait': {
        'wide': {'slow': .2, 'steady': .15, 'fast': .1}, 'mix': 0,
        'context': {'medium_close': 9, 'over_shoulder': 8, 'close': 7, 'medium': 5, 'wide': 1},
        'landscape': {'medium_close': 6, 'wide': 7, 'medium': 6},
        'crowd': {'medium': 8, 'medium_close': 7, 'wide': 5},
        'action': {'medium_close': 8, 'medium': 7, 'wide': 2},
        'dialogue': {'over_shoulder': 10, 'medium_close': 9, 'close': 7},
        'reaction': {'close': 10, 'medium_close': 9},
        'detail': {'detail': 9, 'medium_close': 7, 'close': 4}},
    'dynamic': {
        'wide': {'slow': .4, 'steady': .33, 'fast': .28}, 'mix': 5,
        'context': {'wide': 5, 'medium': 5, 'medium_close': 5, 'close': 5, 'over_shoulder': 5, 'extreme_wide': 4, 'extreme_close': 2},
        'landscape': {'extreme_wide': 9, 'wide': 7, 'medium': 3},
        'crowd': {'wide': 7, 'extreme_wide': 6, 'medium': 5, 'medium_close': 3},
        'action': {'wide': 6, 'medium': 6, 'medium_close': 5, 'extreme_wide': 4, 'close': 4},
        'dialogue': {'over_shoulder': 8, 'close': 6, 'medium_close': 6, 'medium': 4},
        'reaction': {'close': 8, 'extreme_close': 6, 'medium_close': 6},
        'detail': {'extreme_close': 10, 'detail': 9, 'medium': 3}},
}
MODES = frozenset({'panorama', *PROFILES})
FACES = frozenset({'over_shoulder', 'close', 'medium_close'})
_SHOWN_DETAIL = re.compile(r'\b(?:крупно|ладон\w*|пальц\w*|close-?up|fingers?|palm)\b', re.I)


def source_key(scene):
    values = [scene.get(k) for k in ('source_quote', 'source_start', 'source_end')]
    if show := (scene.get('frame_cast') or {}).get('show'):
        values.append(show)
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def human_count(project, scene):
    """An animal or an unbound observer must not manufacture an OTS partner."""
    from .subject_policy import enrich
    from .domain import is_nonhuman_character
    registry = enrich(project.get('characters') or [], project.get('cast_bible'))
    chosen = set(scene.get('characters') or []) | set(scene.get('character_ids') or [])
    selected = [c for c in registry if any(c.get(k) in chosen for k in ('id', 'cast_id', 'name', 'canonical_name'))]
    if selected:
        return sum(not is_nonhuman_character(c) and c.get('identity_scope') != 'collective'
                   for c in selected) + len(scene.get('episodic_people') or [])
    # Without registry evidence do not infer two people from two arbitrary names.
    participants = (scene.get('visual_content') or {}).get('participants') or []
    if participants:
        return sum(isinstance(p, dict) and p.get('kind') == 'human' for p in participants)
    return len(scene.get('episodic_people') or [])


def cues(project, scene):
    approved = scene.get('visual_content') or scene.get('frame_focus') or {}
    text = ' '.join(str(approved.get(k) or '') for k in ('visual_direction', 'action', 'state')).strip()
    decided = scene.get('frame_cast') or {}
    if not text:
        # The picture shows the described action, not the words of the narrator.
        text = str(decided.get('show') or scene.get('source_quote') or scene.get('beat') or '')
    humans = human_count(project, scene)
    if PATTERNS['detail'].search(text) or decided.get('show') and _SHOWN_DETAIL.search(text): kind = 'detail'
    elif PATTERNS['action'].search(text): kind = 'action'
    elif PATTERNS['dialogue'].search(text) and humans >= 2: kind = 'dialogue'
    elif PATTERNS['reaction'].search(text) and humans: kind = 'reaction'
    elif scene.get('source_groups') or decided.get('others') or PATTERNS['crowd'].search(text): kind = 'crowd'
    elif PATTERNS['landscape'].search(text): kind = 'landscape'
    else: kind = 'context'
    place = str(approved.get('place') or scene.get('location_ref') or scene.get('location') or '').strip()
    if place in ('Обстановка по исходному фрагменту', 'Исходная обстановка'): place = ''
    episode = (scene.get('storyboard_frame') or {}).get('semantic_episode')
    return kind, humans, place, episode


def build_plan(project, scenes):
    """Choose coverage as a sequence, including frames outside a scoped request."""
    if project.get('camera_mode') in PROFILES:
        return _profile_plan(project, scenes)
    weights = {
        'context': {'wide': 7, 'extreme_wide': 5, 'medium': 4},
        'landscape': {'extreme_wide': 9, 'wide': 8, 'medium': 1},
        'crowd': {'wide': 8, 'extreme_wide': 7, 'medium': 3},
        'action': {'wide': 8, 'medium': 6, 'extreme_wide': 3},
        'dialogue': {'over_shoulder': 7, 'medium': 6, 'wide': 5},
        'reaction': {'close': 7, 'medium': 6, 'wide': 4},
        'detail': {'detail': 12, 'medium': 5, 'wide': 1},
    }
    target = {'slow': .72, 'steady': .62, 'fast': .53}.get(project.get('camera_pacing'), .62)
    result, history, wide_count = {}, [], 0
    previous_place, previous_episode = '', None
    ordered = sorted(scenes, key=lambda row: row.get('position', 0))
    for ordinal, row in enumerate(ordered):
        scene = row.get('data', row)
        key = row.get('id', row.get('scene_id', ordinal))
        if scene.get('frame_composition'):
            # Preserve approved camera wording, including an explicit Preserve.
            result[key] = None
            history.append(None)
            continue
        kind, humans, place, episode = cues(project, scene)
        new_space = bool(place and previous_place and place != previous_place)
        new_episode = episode is not None and previous_episode is not None and episode != previous_episode
        establishing = (not history or new_space or new_episode) and kind not in ('detail', 'reaction')
        scores = dict(weights[kind])
        if establishing:
            scores.update(extreme_wide=12 if kind in ('landscape', 'crowd', 'context') else 6,
                          wide=11 if kind in ('action', 'dialogue') else 9)
        elif kind in ('context', 'dialogue') and humans:
            # Wide shots alternate with people, as the profile promises, also where no word asks for it.
            recent = {p['shot'] for p in history[-6:] if p}
            if len(history) >= 3 and not recent & {'over_shoulder', 'close', 'detail'}:
                scores['over_shoulder' if humans > 1 else 'close'] = 13
        last = history[-1] if history else None
        prior = history[-2] if len(history) > 1 else None
        for shot in scores:
            if last and shot in WIDE and last['shot'] in WIDE:
                scores[shot] -= 2
                if prior and prior['shot'] in WIDE: scores[shot] -= 4
            if last and shot == last['shot']:
                scores[shot] -= 4
                if prior and prior['shot'] == shot: scores[shot] -= 6
            if shot in WIDE and wide_count < target * (len(history) + 1):
                scores[shot] += 3
        shot = max(scores, key=scores.get)
        if shot == 'over_shoulder' and humans < 2:
            shot = 'medium'
        if shot in WIDE and kind in ('landscape', 'crowd'):
            angles = ['high', 'eye_three_quarter', 'side']
        elif shot in WIDE and kind == 'action':
            angles = ['side', 'low', 'eye_three_quarter']
        else:
            angles = ['eye_three_quarter', 'side']
        angle = next((a for a in angles if not last or a != last['angle']), angles[0])
        placement = 'relationship' if kind == 'dialogue' else ('depth' if shot in WIDE else 'thirds')
        plan = {'version': VERSION, 'source_key': source_key(scene), 'shot': shot,
                'angle': angle, 'placement': placement, 'category': kind,
                'human_count': humans, 'establishing': establishing,
                'reason': ('Новое место/эпизод: показать обстановку.' if establishing else {
                    'detail': 'В источнике есть важная предметная или телесная деталь.',
                    'action': 'Показать действие и его пространственное направление.',
                    'dialogue': 'Связать уже присутствующих собеседников.',
                    'reaction': 'Сделать описанную реакцию читаемой.',
                    'landscape': 'Показать масштаб и устройство места.',
                    'crowd': 'Сохранить масштаб описанной группы.',
                    'context': 'Контекстный план с отличием от предыдущей постановки.'}[kind])}
        result[key] = plan
        history.append(plan)
        wide_count += shot in WIDE
        if place: previous_place = place
        if episode is not None: previous_episode = episode
    return result


def _angle(mode, shot, kind, history):
    recent = [p['angle'] for p in history[-2:] if p]
    if kind in ('landscape', 'crowd') and shot in WIDE:
        order = ['high', 'eye_three_quarter', 'low' if mode == 'dynamic' else 'side']
    elif mode == 'dynamic':
        accents = [p['angle'] for p in history[-6:] if p]
        if kind in ('action', 'reaction') and history and 'dutch' not in accents:
            return 'dutch'
        order = ['low', 'side', 'eye_three_quarter'] if kind == 'action' else ['eye_three_quarter', 'low', 'high', 'side']
    elif mode == 'cinema' and kind == 'action':
        order = ['low', 'side', 'eye_three_quarter']
    elif mode == 'cinema' and shot in WIDE | {'medium'}:
        order = ['eye_three_quarter', 'side', 'high']
    else:
        order = ['eye_three_quarter', 'side']
    return next((a for a in order if a not in recent), next((a for a in order if a not in recent[-1:]), order[0]))


def _profile_plan(project, scenes):
    mode = project['camera_mode']
    profile = PROFILES[mode]
    target = profile['wide'].get(project.get('camera_pacing'), profile['wide']['steady'])
    result, history, wide_count = {}, [], 0
    previous_place, previous_episode = '', None
    for ordinal, row in enumerate(sorted(scenes, key=lambda row: row.get('position', 0))):
        scene = row.get('data', row)
        key = row.get('id', row.get('scene_id', ordinal))
        if scene.get('frame_composition'):
            result[key] = None
            history.append(None)
            continue
        kind, humans, place, episode = cues(project, scene)
        establishing = not history or bool(place and previous_place and place != previous_place) or (
            episode is not None and previous_episode is not None and episode != previous_episode)
        establishing = establishing and kind not in ('detail', 'reaction')
        scores = dict(profile[kind])
        if establishing:
            scores['wide'] = 13 if mode != 'portrait' else 10
            scores['medium'] = scores.get('medium', 0) + 4
        done = [p for p in history if p]
        last, before = (done[-1]['shot'] if done else ''), [p['shot'] for p in done[-6:]]
        for shot in scores:
            if shot == last: scores[shot] -= 7
            elif shot in before[-2:]: scores[shot] -= 2
            if shot in WIDE:
                if last in WIDE and not establishing: scores[shot] -= 3
                scores[shot] += 2 if wide_count < target * (len(done) + 1) else -3
            if shot not in before: scores[shot] += profile['mix']      # the promised full mix
        if mode == 'dynamic' and last in ('close', 'medium_close') and 'extreme_close' in scores and 'extreme_close' not in before:
            scores['extreme_close'] += 9                               # building up to the extreme close-up
        # Objects mode is about places and things: the camera never settles on a face.
        if humans < 2 or project.get('mode') == 'objects': scores.pop('over_shoulder', None)
        if not humans or project.get('mode') == 'objects':
            # Nobody is there to react: a thing gets the close shot instead.
            faces = max((scores.pop(s) for s in FACES if s in scores), default=None)
            if faces is not None and not scene.get('source_groups') and kind not in ('crowd', 'landscape'):
                scores['detail'] = max(scores.get('detail', faces), faces) - (7 if last == 'detail' else 0)
        shot = max(scores or {'medium': 0}, key=(scores or {'medium': 0}).get)
        plan = {'version': VERSION, 'mode': mode, 'source_key': source_key(scene), 'shot': shot,
                'angle': _angle(mode, shot, kind, history),
                'placement': 'relationship' if shot == 'over_shoulder' or kind == 'dialogue' else 'depth' if shot in WIDE else 'thirds',
                'category': kind, 'human_count': humans, 'establishing': establishing,
                'reason': 'Новое место/эпизод: показать обстановку.' if establishing else 'План выбран по событию кадра и соседним кадрам.'}
        result[key] = plan
        history.append(plan)
        wide_count += shot in WIDE
        if place: previous_place = place
        if episode is not None: previous_episode = episode
    return result


def selection(project, scene):
    if project.get('camera_mode') not in MODES or scene.get('frame_composition'):
        return None
    value = scene.get('panorama_camera')
    if (isinstance(value, dict) and value.get('version') == VERSION
            and value.get('source_key') == source_key(scene)
            and value.get('mode', 'panorama') == project['camera_mode']
            and value.get('shot') in SHOTS and value.get('angle') in ANGLES
            and value.get('placement') in PLACEMENTS
            and (value['shot'] != 'over_shoulder' or human_count(project, scene) >= 2)):
        return value
    return build_plan(project, [{'id': 'current', 'data': scene}])['current']


# A share of the frame made giants: the model kept the far background and enlarged the person to the asked height.
SCALE = 'People are in true proportion to the doors, cars and lamps beside them; never giants.'


def instruction(project, scene):
    plan = selection(project, scene)
    if plan is None:
        return ''
    subject = {
        'extreme_wide': 'Environment dominates; people small and at true scale. ' + SCALE,
        'wide': 'Setting/action dominate; the camera stands near the people. ' + SCALE,
        'medium': 'Keep setting around the source action.',
        'over_shoulder': 'Past one existing participant toward the other; no extra observer.',
        'close': 'Source-described reaction, with setting visible.',
        'detail': 'Source-required detail only; intentional body cropping allowed.',
        'medium_close': 'Head and chest, readable face, setting behind.',
        'extreme_close': 'One detail fills the frame; intentional body cropping allowed.',
    }[plan['shot']]
    if plan.get('human_count', 0) == 0 and plan['shot'] in WIDE:
        subject = 'Environment dominates; true subject scale; no added human scale figure.'
    return (f"CAMERA: {SHOTS[plan['shot']]}; {ANGLES[plan['angle']]}; {PLACEMENTS[plan['placement']]}. "
            + subject + ' Refs: identity, not cropping. Keep action/place/cast/detail and screen direction/sides. '
            + ('Plausible vantage; no other people/props/events.' if (scene.get('frame_cast') or {}).get('around')
               else 'Plausible vantage; no extra people/props/events.'))


def owns_framing(project, scene):
    if project.get('camera_mode') not in MODES:
        return False
    composition = scene.get('frame_composition')
    return not composition or composition.get('shot_size') != 'preserve'


def wide_framing(project, scene):
    if scene.get('frame_composition'):
        return (scene['frame_composition'] or {}).get('shot_size') == 'wide'
    plan = selection(project, scene)
    return bool(plan and plan['shot'] in WIDE)
