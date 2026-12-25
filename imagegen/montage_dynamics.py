"""One "Dynamics" setting: places moving joins and camera accents by the meaning of the narration.

Pure local rules, no AI calls. Manual joins and accents are never touched; everything placed here is marked
`automatic` and can be removed in one click.
"""
from bisect import bisect_right
import hashlib
import json
import logging
import re

from .db import uid
from .domain import DomainError

log = logging.getLogger(__name__)

# share of joins that move, minimum distance between them, their length; accents per minute, distance, strength
LEVELS = {
    'calm': {'share': .16, 'gap': 11_000, 'length': 520, 'accents': 1, 'space': 16_000, 'strength': 45},
    'lively': {'share': .34, 'gap': 5_500, 'length': 400, 'accents': 3, 'space': 8_000, 'strength': 70},
    'punchy': {'share': .58, 'gap': 3_000, 'length': 320, 'accents': 6, 'space': 4_500, 'strength': 100},
}
# A digital glitch looks foreign in most stories, so only a person can place it.
STRONG = {'calm': ('burn', 'wipe', 'dissolve'), 'lively': ('zoom', 'burn', 'wipe'), 'punchy': ('zoom', 'burn', 'wipe')}
USUAL = {'calm': ('dissolve', 'slide', 'dissolve', 'wipe'), 'lively': ('slide', 'whip', 'wipe', 'zoom'),
         'punchy': ('whip', 'zoom', 'slide', 'whip', 'wipe')}
JOIN_SOUND = {'zoom': 'whoosh', 'whip': 'sweep', 'slide': 'sweep', 'burn': 'burn', 'wipe': 'whoosh', 'glitch': 'glitch'}
ACCENT_SOUND = {'punch': 'hit', 'pull': 'whoosh', 'shake': 'hit', 'flash': 'hit', 'freeze': 'shutter'}

# «Спокойно» and «Ударно» stay calmer and livelier than the channel, whose share of moving joins is «Живо».
AS_CHANNEL = {'calm': .6, 'lively': 1, 'punchy': 1.4}

_CUES = (
    ('shake', 4, r'взрыв\w*|взорва\w*|рухнул\w*|обруш\w*|землетряс\w*|грохот\w*|грохн\w*|выстрел\w*|удар(?:ил\w*|а|ы|ом)?'
                 r'|столкн\w*|крушени\w*|разруш\w*|explo\w+|collaps\w+|earthquake\w*|crash\w*|gunshot\w*|destroy\w*'),
    ('flash', 4, r'вспыхн\w*|вспышк\w*|молни\w+|озари\w*|ослепи\w*|flash\w*|lightning|blinding'),
    ('freeze', 3, r'фотографи\w+|снимок|снимк\w+|фотокамер\w*|замер(?:ла|ли|ло)?|застыл\w*|photograph\w*|snapshot\w*|froze'),
    ('zoom', 3, r'внезапно|вдруг|неожиданно|никогда|никто|впервые|единственн\w+|тайн\w+|секрет\w*|загадк\w+|загадочн\w+'
                r'|невероятн\w+|исчез\w*|пропал\w*|погиб\w*|смерт\w+|убит\w*|убийств\w*|проклят\w+|но\s+(?:это|всё|все|самое|главное|вскоре)'
                r'|suddenly|never|nobody|secret\w*|myster\w+|vanish\w*|disappear\w*|incredib\w+|death|killed|first\s+time'),
)
_CUES = tuple((kind, weight, re.compile(r'(?<!\w)(?:' + words + r')(?!\w)', re.I)) for kind, weight, words in _CUES)
_BIG_NUMBER = re.compile(r'(?<!\w)\d[\d \u00a0]{2,}(?!\w)')
_LOUD = re.compile(r'[^.!?…]*!')


def _alignment(service, project_id, doc):
    """[(char_start, timeline ms)] of recognised words, when this narration was already recognised for this script."""
    from .montage_voice_fit import audio_binding, repair_word_timings
    try:
        voice = audio_binding(service, project_id, doc)
        if not voice:
            return []
        story = service.project(project_id)['story']
        from .voice_alignment import build_report
        from .voice_asr import repair_cache_matches
        for path in (service.root / 'voice/asr' / (voice['sha256'] + '.json'),
                     service.root / 'montage-voice-fit/asr' / voice['sha256']
                     / hashlib.sha256(story.encode()).hexdigest() / 'recognized.json'):
            if not path.is_file():
                continue
            asr = json.loads(path.read_text(encoding='utf-8'))
            if not repair_cache_matches(asr, story):
                continue
            words = repair_word_timings(build_report({'project': {'id': project_id, 'story': story}, 'scenes': []}, asr))
            shift = voice['offset_ms'] - voice['trim_in_ms']
            return [(word['char_start'], word['start'] * 1000 + shift) for word in words['words']]
    except (ValueError, KeyError, OSError, DomainError) as error:
        log.info('Word timings unavailable for accents: %s', type(error).__name__)
    return []


def _clock(row, words, starts):
    """Milliseconds from the start of the clip at which the given character of its quote is spoken."""
    def at(char):
        estimate = row['length_ms'] * char / max(1, len(row['quote']))
        if words and row['char_start'] is not None:
            index = bisect_right(starts, row['char_start'] + char) - 1
            if index >= 0 and words[index][0] >= row['char_start']:
                exact = words[index][1] - row['start_ms']
                if -300 <= exact < row['length_ms']:
                    return max(0., exact)
        return estimate
    return at


def fragments(service, project_id, edit):
    """Visible clips with the exact piece of the script spoken over each of them, in timeline order."""
    doc, timeline = edit['document'], edit['timeline']
    story = service.project(project_id).get('story') or ''
    states = {row['id']: json.loads(row['data']) for row in service.db.all(
        '''SELECT s.id,r.data FROM scenes s JOIN scene_revisions r
           ON r.scene_id=s.id AND r.revision=s.current_revision WHERE s.project_id=?''', (project_id,))}
    raw_clips = {clip['edit_clip_id']: clip for clip in doc['clips']}
    words = _alignment(service, project_id, doc)
    starts = [word[0] for word in words]
    result = []
    for clip in timeline['clips']:
        raw = raw_clips[clip['edit_clip_id']]
        data = states.get(raw.get('scene_id') or raw.get('origin_scene_id'), {})
        proof = raw.get('voice_source_binding') or {key: data.get('source_' + key) for key in ('start', 'end', 'quote')}
        quote, begin, end = proof.get('quote'), proof.get('start'), proof.get('end')
        exact = type(begin) is int and type(end) is int and 0 <= begin < end <= len(story) and story[begin:end] == quote
        if not isinstance(quote, str) or not quote.strip() or not (exact or quote in story):
            quote, exact = '', False
        if not exact and quote and story.count(quote) == 1:
            begin, exact = story.index(quote), True
            end = begin + len(quote)
        row = {'clip_id': clip['edit_clip_id'], 'start_ms': clip['start_ms'], 'length_ms': clip['base_duration_ms'],
               'quote': quote, 'char_start': begin if exact else None, 'char_end': end if exact else None,
               'place': next((data[key] for key in ('location_ref', 'location_id', 'location') if data.get(key)), None),
               'overlay': bool(raw.get('footage_overlay'))}
        row['at'] = _clock(row, words, starts)
        result.append(row)
    return result


def _join_weight(left, right, story):
    """How much this cut deserves a visible move: a new chapter or place yes, the middle of a sentence no."""
    from .montage_titles import chapter_label
    if not left['quote'] or not right['quote']:
        return 1.
    weight = 0.
    if chapter_label(right['quote']):
        weight += 4
    if left['place'] and right['place'] and left['place'] != right['place']:
        weight += 2
    if left['char_end'] is not None and right['char_start'] is not None and left['char_end'] <= right['char_start']:
        if '\n' in story[left['char_end'] - 1:right['char_start'] + 1]:
            weight += 2
    return weight + (1 if re.search(r'[.!?…]["»”)]*\s*$', left['quote']) else -2)


def _rotate(pool, recent):
    """Next kind that differs from the last two whenever the pool allows it."""
    for avoid in (recent[-2:], recent[-1:], []):
        fresh = [kind for kind in pool if kind not in avoid]
        if fresh:
            return min(fresh, key=lambda kind: (recent.count(kind), pool.index(kind)))


def channel_joins(joins):
    """{name in the study: share} -> {montage join: share}. A glitch is left to a person here too."""
    from .style_study.abilities import MONTAGE_JOINS
    result = {}
    for name, share in (joins or {}).items():
        kinds = [kind for kind in MONTAGE_JOINS.get(name, ()) if kind != 'glitch']
        result.update({kind: share / len(kinds) for kind in kinds})
    return result


def plan_joins(rows, story, level, manual, channel=None):
    """`channel` is the result of `channel_joins`: only these joins, about as often as the channel has them."""
    rule = LEVELS[level]
    if channel is not None:
        if not sum(channel.values()):
            return []
        share = min(.9, sum(channel.values()) / 100 * AS_CHANNEL[level])
        rule = {**rule, 'share': share, 'gap': max(1200, min(rule['gap'], rule['gap'] * rule['share'] / share))}
    pairs = [(left, right) for left, right in zip(rows, rows[1:])
             if min(left['length_ms'], right['length_ms']) >= 1200]
    weighted = sorted(((_join_weight(left, right, story), index) for index, (left, right) in enumerate(pairs)),
                      key=lambda entry: (-entry[0], entry[1]))
    placed = [right['start_ms'] for left, right in zip(rows, rows[1:]) if (left['clip_id'], right['clip_id']) in manual]
    limit = max(1, round(len(pairs) * rule['share'])) if pairs else 0
    chosen = []
    for weight, index in weighted:
        left, right = pairs[index]
        if len(chosen) >= limit or weight < 0 and channel is None:
            break
        if ((left['clip_id'], right['clip_id']) in manual
                or any(abs(right['start_ms'] - other) < rule['gap'] for other in placed)):
            continue
        placed.append(right['start_ms'])
        chosen.append((index, weight))
    result, recent = [], []
    for index, weight in sorted(chosen):
        left, right = pairs[index]
        if channel is None:
            kind = _rotate(STRONG[level] if weight >= 3 else USUAL[level], recent)
        else:       # the kind that lags most behind its share
            kind = max(channel, key=lambda name: channel[name] / sum(channel.values()) * (len(recent) + 1) - recent.count(name))
        recent.append(kind)
        row = {'left': left['clip_id'], 'right': right['clip_id'], 'kind': kind, 'automatic': True,
               'duration_ms': min(rule['length'] + (180 if kind in ('burn', 'wipe') else 0),
                                  int(min(left['length_ms'], right['length_ms']) * .4))}
        if kind in JOIN_SOUND:
            row['sound'] = JOIN_SOUND[kind]
        result.append(row)
    return result


def plan_accents(rows, level, manual, joins, moves=None):
    """`manual` holds timeline moments of accents placed by hand; `joins` are timeline starts of moving joins."""
    rule = LEVELS[level]
    zooms = [kind for kind, name in (('punch', 'наезд'), ('pull', 'отъезд')) if moves is None or name in moves]
    refused = set() if moves is None or 'тряска' in moves else {'shake'}
    found = []
    for row in rows:
        if not row['quote'] or row['length_ms'] < 1500 or row['overlay']:
            continue
        cues = [(kind, weight, match.start()) for kind, weight, pattern in _CUES for match in pattern.finditer(row['quote'])]
        cues += [('zoom', 2, match.start()) for match in _BIG_NUMBER.finditer(row['quote'])]
        cues += [('zoom', 1, match.start() + len(match.group()) - len(match.group().lstrip()))
                 for match in _LOUD.finditer(row['quote'])]
        for kind, weight, char in cues:
            kind = 'zoom' if kind in refused or level == 'calm' else kind
            if kind == 'zoom' and not zooms:
                continue
            offset = row['at'](char)
            if offset <= row['length_ms'] - 700:
                found.append((weight, row['start_ms'] + offset, offset, kind, row['clip_id']))
    found.sort(key=lambda entry: (-entry[0], entry[1]))
    total = (rows[-1]['start_ms'] + rows[-1]['length_ms']) if rows else 0
    limit = max(1, round(total / 60_000 * rule['accents'])) if found else 0
    chosen, moments = [], list(manual)
    for entry in found:
        if len(chosen) >= limit:
            break
        at = entry[1]
        if any(abs(at - other) < rule['space'] for other in moments) or any(-600 < at - other < 900 for other in joins):
            continue
        moments.append(at)
        chosen.append(entry)
    result, last_zoom = [], 'pull'
    for _, _, offset, kind, clip_id in sorted(chosen, key=lambda entry: entry[1]):
        if kind == 'zoom':
            kind = last_zoom = 'pull' if 'pull' in zooms and (last_zoom == 'punch' or 'punch' not in zooms) else 'punch'
        row = {'id': uid(), 'clip_id': clip_id, 'offset_ms': round(offset), 'kind': kind,
               'strength': rule['strength'], 'automatic': True}
        if level != 'calm' or kind == 'freeze':
            row['sound'] = ACCENT_SOUND[kind]
        result.append(row)
    return result


def suggest(service, project_id, data):
    from .montage_motion import MAX_ACCENTS, OVERLAPPING, resolve_accents
    level = data.get('level')
    if level not in LEVELS:
        raise DomainError('Выберите динамику: спокойно, живо или ударно.')
    edit = service.editing.get(project_id)
    if data.get('expected_revision') != edit['revision']:
        raise DomainError('Монтаж изменился. Повторите расстановку.', 409)
    doc, timeline = edit['document'], edit['timeline']
    rows = fragments(service, project_id, edit)
    if len(rows) < 2:
        raise DomainError('Добавьте в монтаж хотя бы два клипа.')
    from .style_study.profile import montage
    project = service.project(project_id)
    channel = montage(service, project)
    kept = [row for row in doc.get('transitions', []) if not row.get('automatic')]
    transitions = (plan_joins(rows, project.get('story') or '', level,
                              {(row['left'], row['right']) for row in kept},
                              None if channel['joins'] is None else channel_joins(channel['joins']))
                   if data.get('transitions', True) else [])
    begins = {row['clip_id']: row['start_ms'] for row in rows}
    joins = [begins[row['right']] for row in (*kept, *transitions)
             if row['kind'] in OVERLAPPING and row['right'] in begins]
    own = [row for row in doc.get('accents', []) if not row.get('automatic')]
    accents = (plan_accents(rows, level, [row['start_ms'] for row in resolve_accents(own, timeline)], joins,
                            channel['moves'])
               if data.get('accents', True) else [])
    return {'revision': edit['revision'], 'by_profile': any(value is not None for value in channel.values()), 'transitions': transitions, 'accents': accents[:max(0, MAX_ACCENTS - len(own))]}
