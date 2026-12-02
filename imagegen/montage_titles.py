"""Source-bound lower thirds for montage preview and export."""

from base64 import b64encode
from bisect import bisect_right
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont

from .db import uid
from .domain import DomainError

MAX_TITLES = 80
MAX_SUGGESTIONS = 16
FONT = Path(__file__).with_name('static') / 'fonts' / 'science-atlas.ttf'
LABEL_ID = re.compile(r'[A-Za-z0-9_-]{1,100}')
_RESEARCHERS = (
    (re.compile(r'\b(?:археолог\w*|archaeolog\w*)\b', re.I), 'Археолог'),
    (re.compile(r'\b(?:историк\w*|historian\w*)\b', re.I), 'Историк'),
    (re.compile(r'\b(?:исследовател\w*|researcher\w*)\b', re.I), 'Исследователь'),
)
_GENERIC_PLACE = re.compile(
    r'(?:город|деревня|поселени[ея]|руины|улица|дорога|долина|холм|гора|дом|кладбище|'
    r'площадь|ограда|стена|городские улицы|городская площадь|зал|комната|'
    r'(?:неизвестная|новая|старая|главная) улица|city|town|street|ruins|square|unknown place)', re.I)
_STREET = re.compile(
    r'\b(?:на|по|вдоль)\s+улиц(?:е|ы)\s+[«"]?([А-ЯЁ][а-яё-]{2,}(?:\s+[А-ЯЁ][а-яё-]{2,}){0,2})'
    r"|\b(?:on|along)\s+([A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+){0,2}\s+(?:Street|Road|Avenue|Lane))")


def clean_text(value, maximum, *, required=False):
    if not isinstance(value, str) or len(value) > maximum * 2:
        raise DomainError('Недопустимый текст подписи.')
    if any(ord(char) < 32 and char not in '\t\n\r' for char in value):
        raise DomainError('Недопустимый текст подписи.')
    value = ' '.join(value.split())
    if len(value) > maximum or (required and not value):
        raise DomainError(f'Текст подписи должен содержать не более {maximum} символов.')
    return value


def appearance(data):
    if not isinstance(data, dict) or data.get('kind') not in ('place', 'person'):
        raise DomainError('Выберите подпись места или человека.')
    return (data['kind'], clean_text(data.get('text', ''), 84, required=True),
            clean_text(data.get('subtitle', ''), 78))


def milliseconds(value, minimum=0, maximum=86_400_000):
    if type(value) not in (int, float) or not minimum <= value <= maximum or not math.isfinite(value):
        raise DomainError('Недопустимое время подписи.')
    return round(value, 3)


def validate_titles(rows):
    if not isinstance(rows, list) or len(rows) > MAX_TITLES:
        raise DomainError(f'Допускается до {MAX_TITLES} подписей в одном монтаже.')
    used = set()
    result = []
    for value in rows:
        kind, text, subtitle = appearance(value)
        identity = value.get('id')
        if not isinstance(identity, str) or not LABEL_ID.fullmatch(identity) or identity in used:
            raise DomainError('Некорректный идентификатор подписи.')
        used.add(identity)
        title = {'id': identity, 'kind': kind, 'text': text, 'subtitle': subtitle,
                 'duration_ms': milliseconds(value.get('duration_ms'), 500, 12_000)}
        clip_id = value.get('clip_id')
        if clip_id is not None:
            if not isinstance(clip_id, str) or not LABEL_ID.fullmatch(clip_id):
                raise DomainError('Некорректная привязка подписи к клипу.')
            title.update(clip_id=clip_id, offset_ms=milliseconds(value.get('offset_ms', 0)))
        else:
            title['start_ms'] = milliseconds(value.get('start_ms'))
        result.append(title)
    return result


def resolve(titles, timeline):
    clips = {clip['edit_clip_id']: clip for clip in timeline['clips']}
    result = []
    for title in titles:
        clip_id = title.get('clip_id')
        if clip_id:
            clip = clips.get(clip_id)
            if not clip:
                continue
            start = clip['start_ms'] + title.get('offset_ms', 0)
            limit = clip.get('base_end_ms', clip['start_ms'] + clip['base_duration_ms'])
        else:
            start, limit = title['start_ms'], timeline['duration_ms']
        end = min(timeline['duration_ms'], limit, start + title['duration_ms'])
        if end - start >= 1000 / 24:
            result.append({**title, 'start_ms': start, 'end_ms': end})
    return sorted(result, key=lambda item: item['start_ms'])


def _specific(value):
    return (isinstance(value, str) and 2 <= len(value) <= 84 and any(c.isupper() for c in value)
            and not _GENERIC_PLACE.fullmatch(value.strip())
            and not re.search(r'\b(?:фрагмент|обстановка|неизвестн\w*)\b', value, re.I))


def _mentioned(label, quote):
    from .entity_identity import words
    name, source = words(label), words(quote)
    return bool(name) and any(source[i:i + len(name)] == name for i in range(len(source) - len(name) + 1))


def _scene_label(data, quote, people, places):
    visible = {str(v).casefold() for v in (*(data.get('characters') or ()), *(data.get('character_ids') or ()))}
    visible.update(str(p['name']).casefold() for p in (data.get('visual_content') or {}).get('participants', [])
                   if isinstance(p, dict) and p.get('name') and p.get('kind') == 'human')
    excluded = {str(v).casefold() for field in ('offscreen_characters', 'voice_only_characters', 'depicted_people')
                for v in (data.get(field) or ())}
    for who, role, aliases in people:
        name = who['name']
        if (visible.intersection((who['id'].casefold(), (who.get('cast_id') or '').casefold(), name.casefold()))
                and name.casefold() not in excluded and who['id'].casefold() not in excluded
                and any(_mentioned(alias, quote) for alias in aliases)):
            return 'person', name, role
    for key in ('location_ref', 'location_id', 'location', 'visual_place'):
        name = places.get(data.get(key))
        if name and _mentioned(name, quote):
            return 'place', name, ''
    street = _STREET.search(quote)
    if street:
        return 'place', ('Улица ' + street[1] if street[1] else street[2]), ''
    return None


def suggest(service, project_id):
    from .montage_voice_fit import audio_binding
    project = service.project(project_id)
    edit = service.editing.get(project_id)
    doc, timeline = edit['document'], edit['timeline']
    story = project.get('story') or ''
    states = {row['id']: json.loads(row['data']) for row in service.db.all(
        '''SELECT s.id,r.data FROM scenes s JOIN scene_revisions r
           ON r.scene_id=s.id AND r.revision=s.current_revision WHERE s.project_id=?''', (project_id,))}
    places = {}
    for row in service.db.all('SELECT id,name FROM locations WHERE project_id=?', (project_id,)):
        if _specific(row['name']):
            places[row['name']] = places[row['id']] = row['name']
    people = []
    for row in service.db.all('SELECT id,cast_id,name,description,aliases FROM characters WHERE project_id=?', (project_id,)):
        opening = re.split(r'[,.;!?]', row['description'], maxsplit=1)[0]
        role = next((role for pattern, role in _RESEARCHERS
                     if (match := pattern.search(opening)) and
                     (not opening[:match.start()].strip() or re.fullmatch(
                         r'(?:[а-яё-]+(?:ый|ая|ий|ой|ее)\s+|(?:a|an|british|american|french|german|local|field|lead|chief|senior)\s+){1,4}',
                         opening[:match.start()].lower()))), '')
        if role and _specific(row['name']):
            aliases = json.loads(row['aliases'] or '[]')
            people.append((row, role, [row['name'], *(a for a in aliases if isinstance(a, str) and len(a.split()) > 1)]))

    voice = doc.get('voice_fit') or {}
    verified = False
    if doc.get('timing_mode') == 'voice_fit' and voice.get('audio_binding'):
        try:
            verified = voice['audio_binding'] == audio_binding(service, project_id, doc)
        except DomainError:
            pass
    cues = {c['clip_id']: c for c in voice.get('cues', []) if c.get('clip_id')} if verified else {}
    raw_clips = {c['edit_clip_id']: c for c in doc['clips']}
    occupied = resolve(doc.get('titles', []), timeline)
    seen = {(row['kind'], row['text'].casefold()) for row in doc.get('titles', [])}
    suggestions = []
    last = float('-inf')
    for clip in timeline['clips']:
        cid, start = clip['edit_clip_id'], clip['start_ms']
        length = clip['base_duration_ms']
        if length < 1400 or start - last < 7000:
            continue
        raw = raw_clips[cid]
        data = states.get(raw.get('scene_id') or raw.get('origin_scene_id'), {})
        proof = raw.get('voice_source_binding') or {
            key: data.get('source_' + key) for key in ('start', 'end', 'quote')}
        quote, a, b = proof.get('quote'), proof.get('start'), proof.get('end')
        if not isinstance(quote, str) or not quote.strip():
            continue
        offsets = type(a) is int and type(b) is int and 0 <= a < b <= len(story)
        if (offsets and quote != story[a:b]) or (not offsets and quote not in story):
            continue
        found = _scene_label(data, quote, people, places)
        if not found:
            continue
        kind, text, subtitle = found
        if (kind, text.casefold()) in seen:
            continue
        cue = cues.get(cid) or {}
        aligned = (cue.get('quote') == quote and abs(cue.get('start_ms', -1) - start) < 50
                   and abs(cue.get('end_ms', -1) - (start + length)) < 50)
        offset = 120
        duration = min(3300, round(length - offset))
        if any(row['start_ms'] < start + offset + duration and
               start + offset < row['end_ms'] for row in occupied):
            continue
        title = {'id': uid(), 'kind': kind, 'text': text, 'subtitle': subtitle,
                 'clip_id': cid, 'offset_ms': offset, 'duration_ms': duration}
        suggestions.append({'title': title, 'start_ms': start + offset,
                            'quote': quote, 'voice_aligned': bool(aligned)})
        seen.add((kind, text.casefold()))
        last = start
        if len(suggestions) >= MAX_SUGGESTIONS:
            break
    return {'revision': edit['revision'], 'suggestions': suggestions}


@lru_cache(maxsize=20)
def _font(size):
    return ImageFont.truetype(str(FONT), size)


def _wrap(text, font, max_width):
    rows, current = [], ''
    for word in text.split():
        if font.getlength(word) > max_width:
            if current:
                rows.append(current)
                current = ''
            fragment = ''
            for char in word:
                if font.getlength(fragment + char) > max_width:
                    rows.append(fragment)
                    fragment = char
                else:
                    fragment += char
            current = fragment
            continue
        proposed = current + ' ' + word if current else word
        if font.getlength(proposed) <= max_width:
            current = proposed
        else:
            rows.append(current)
            current = word
    if current:
        rows.append(current)
    return rows


def sprite(kind, text, subtitle, size):
    width, height = size
    unit = width / 1280

    def scale(value):
        return max(1, round(unit * value))

    padding = scale(18)
    title_font, subtitle_font = _font(scale(34)), _font(scale(19))
    lines = _wrap(text, title_font, scale(680))
    detail = _wrap(subtitle, subtitle_font, scale(680))
    step, sub_step = scale(43), scale(25)
    card_width = max(scale(130), math.ceil(max(
        [title_font.getlength(line) for line in lines] +
        [subtitle_font.getlength(line) for line in detail]))) + padding * 2 + scale(5)
    card_height = padding * 2 + len(lines) * step + len(detail) * sub_step + (scale(3) if detail else 0)
    image = Image.new('RGBA', (card_width, card_height))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, card_width - 1, card_height - 1), radius=scale(7), fill=(15, 20, 28, 224))
    mark = '#87d9ce' if kind == 'place' else '#a9c3ec'
    draw.rounded_rectangle((0, scale(10), scale(4), card_height-scale(10)), radius=scale(2), fill=mark)
    x, y = padding + scale(5), padding
    for line in lines:
        draw.text((x, y), line, font=title_font, fill='#f5f8fc', anchor='lt')
        y += step
    if detail:
        y += scale(3)
        for line in detail:
            draw.text((x, y), line, font=subtitle_font, fill='#b8c7d9', anchor='lt')
            y += sub_step
    return image, scale(64), height - scale(59) - card_height


@lru_cache(maxsize=128)
def _preview(kind, text, subtitle):
    image, x, y = sprite(kind, text, subtitle, (1280, 720))
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return {'image': 'data:image/png;base64,' + b64encode(buffer.getvalue()).decode('ascii'), 'x': x, 'y': y}


def preview(data):
    return _preview(*appearance(data))


def motion(title, time_ms):
    phase = min(1, (time_ms-title['start_ms'])/240, (title['end_ms']-time_ms)/210)
    phase = max(0, phase)
    return phase, 1 - phase * (2 - phase)


class TitleOverlay:
    """Blend just the small active plate, using the same sprite as the browser."""

    def __init__(self, titles, timeline, size):
        self.titles = resolve(titles, timeline)
        self.starts = [t['start_ms'] for t in self.titles]
        self.size = size
        self.cached = {}

    def paint(self, frame, time_ms):
        index = bisect_right(self.starts, time_ms) - 1
        if index < 0:
            return frame
        title = self.titles[index]
        if time_ms >= title['end_ms']:
            return frame
        opacity, shift = motion(title, time_ms)
        if opacity <= 0:
            return frame
        import numpy as np
        from .gpu_pixels import cuda
        cp = cuda()
        if index not in self.cached:
            image, x, y = sprite(title['kind'], title['text'], title['subtitle'], self.size)
            self.cached.clear()
            self.cached[index] = cp.asarray(np.asarray(image)), x, y
        art, x, y = self.cached[index]
        y += round(shift * self.size[0] * 8 / 1280)
        height, width = art.shape[:2]
        result = frame.copy() if isinstance(frame, cp.ndarray) else cp.asarray(np.asarray(frame))
        section = result[y:y+height, x:x+width]
        alpha = art[:, :, 3:4].astype(cp.float32) * (opacity / 255)
        section[...] = cp.rint(section * (1 - alpha) + art[:, :, :3] * alpha).astype(cp.uint8)
        return result
