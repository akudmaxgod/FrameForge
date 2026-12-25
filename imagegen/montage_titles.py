"""Source-bound lower thirds for montage preview and export."""

from base64 import b64encode
from bisect import bisect_right
from functools import lru_cache
from io import BytesIO
import json
import logging
import math
from pathlib import Path
from typing import NamedTuple
import re

from PIL import Image, ImageDraw, ImageFont

from .db import uid
from .domain import DomainError

log = logging.getLogger(__name__)
MAX_TITLES = 80
MAX_SUGGESTIONS = 48
NAME_GAP = 5000
MAX_DETAIL_TITLES = {'date': 8, 'measurement': 4}
_DATE = re.compile(
    r'(?<![\w.-])(?:(?P<year>[12]\d{3}(?:\s*[-–—]\s*[12]\d{3})?)\s+(?:год(?:а|у|ом|е|ы|ов)?|гг?\.)'
    r'|(?P<century>[IVX]{1,6}|\d{1,2})(?:-й|-м|-го)?\s+(?:век(?:а|е|у|ом|ов)?|вв?\.))(?!\w)')
_DATE_NOUN = re.compile(r'\b(?:год(?:а|у|ом|е)|век(?:а|е|у|ом)?)\b', re.I)
_DATE_PART = re.compile(r'\b(начале|начало|начала|середине|середина|середины|конце|конец|конца)\s*$', re.I)
_DATE_SUFFIX = re.compile(r'\s+(до\s+нашей\s+эры|до\s+н\.\s*э\.|нашей\s+эры|н\.\s*э\.)', re.I)
_UNCERTAIN_DATE = re.compile(
    r'\b(?:не|до|после|между|около|примерно|предположительно|возможно|с|от)'
    r'(?:\s+(?:в|к|ранее|позднее|начала|конца))*\s*$', re.I)
_RELATIVE_DATE = re.compile(r'\s+(?:жизни|существования|правления|строительства|работы)\b', re.I)
_SINGLE_PERSON = re.compile(r'1\s+человек(?:а)?', re.I)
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
    if not isinstance(data, dict) or data.get('kind') not in ('place', 'person', 'measurement', 'documentary', 'date'):
        raise DomainError('Выберите тип подписи.')
    return (data['kind'], clean_text(data.get('text', ''), 84, required=True),
            clean_text(data.get('subtitle', ''), 78))


def title_style(data):
    style = data.get('style', 'classic')
    from .montage_title_styles import STYLES
    if style not in STYLES:
        raise DomainError('Выберите оформление подписи.')
    return style


def milliseconds(value, minimum=0, maximum=86_400_000):
    if type(value) not in (int, float) or not minimum <= value <= maximum or not math.isfinite(value):
        raise DomainError('Недопустимое время подписи.')
    return round(value, 3)


def plaque_position(value):
    """A dragged plaque: shares of the free space, the same rule the preview uses."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise DomainError('Некорректная позиция подписи.')
    result = {}
    for axis in ('x', 'y'):
        number = value.get(axis)
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
            raise DomainError('Некорректная позиция подписи.')
        result[axis] = round(min(1.0, max(0.0, float(number))), 4)
    return result


def plaque_origin(title, x, y, width, height, size):
    position = title.get('position')
    if not position:
        return x, y
    return (round(position['x'] * max(0, size[0] - width)),
            round(position['y'] * max(0, size[1] - height)))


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
        if (style := title_style(value)) != 'classic':
            title['style'] = style
        if (position := plaque_position(value.get('position'))) is not None:
            title['position'] = position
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
    for clip in clips.values():
        card=clip.get('documentary_title')
        if not card:
            continue
        length=clip['base_duration_ms']
        offset=min(max(0,length-500),card.get('at_ms',length*card.get('at_fraction',0)))
        start=clip['start_ms']+offset
        end=min(clip['start_ms']+length,start+5200,timeline['duration_ms'])
        if end-start>=1000/24:
            result.append({**card,'id':'documentary-'+clip['edit_clip_id'],'start_ms':start,'end_ms':end})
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
        identities = {alias.casefold() for alias in aliases}
        identities.update((who['id'].casefold(), (who.get('cast_id') or '').casefold()))
        identities.discard('')
        if visible.intersection(identities) and not excluded.intersection(identities):
            if any(_mentioned(alias, quote) for alias in aliases):
                yield 'person', name, role
    scene_places = dict.fromkeys(
        name for key in ('location_ref', 'location_id', 'location', 'visual_place', 'location_name')
        if isinstance(data.get(key), str) and (name := places.get(data[key])))
    for name in scene_places:
        if _mentioned(name, quote):
            yield 'place', name, ''
    street = _STREET.search(quote)
    if street:
        yield 'place', ('Улица ' + street[1] if street[1] else street[2]), ''


def _source_date(quote):
    from .voice_numbers import FORMS, value
    matches = []
    for match in _DATE.finditer(quote):
        year, century = match.group('year', 'century')
        if year:
            matches.append((match.start(), match.end(), year, False))
        elif (number := value([century], allow_roman=True)) and 1 <= number <= 30:
            matches.append((match.start(), match.end(), str(int(number)), True))
    for noun in _DATE_NOUN.finditer(quote):
        if any(start <= noun.start() < end for start, end, _, _ in matches):
            continue
        tokens = list(re.finditer(r'[а-яё]+', quote[max(0, noun.start()-140):noun.start()], re.I))
        if not tokens:
            continue
        base = max(0, noun.start()-140)
        last = tokens[-1]
        if quote[base+last.end():noun.start()].strip():
            continue
        if not FORMS.get(last.group().casefold().replace('ё', 'е'), (0, False))[1]:
            continue
        first = len(tokens)-1
        while first:
            previous, current = tokens[first-1:first+1]
            if (quote[base+previous.end():base+current.start()].strip()
                    or previous.group().casefold().replace('ё', 'е') not in FORMS):
                break
            first -= 1
        number = value([token.group() for token in tokens[first:]])
        century = noun.group().casefold().startswith('век')
        if number and number == int(number) and (1 <= number <= 30 if century else 100 <= number <= 2999):
            matches.append((base+tokens[first].start(), noun.end(), str(int(number)), century))
    for start, end, number, century in sorted(matches):
        part = _DATE_PART.search(quote[:start]) if century else None
        if _RELATIVE_DATE.match(quote, end) or _UNCERTAIN_DATE.search(quote[:part.start() if part else start]):
            continue
        suffix = _DATE_SUFFIX.match(quote, end)
        era = ' до н. э.' if suffix and suffix[1].casefold().startswith('до') else ''
        if century:
            count = int(number)
            roman = 'X'*(count//10) + ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX')[count%10]
            if part:
                opening = {'н':'Начало', 'с':'Середина', 'к':'Конец'}[part[1][0].casefold()]
                return f'{opening} {roman} века{era}', part.start()
            return f'{roman} век{era}', start
        unit = 'годы' if re.search(r'[-–—]', number) else 'год'
        return f'{number} {unit}{era}', start
    return None


# Announcements of numbered parts of any video: "Место 10", "Факт №3", "Пятая причина", "На девятом месте".
_CHAPTER_NOUNS = {
    'мест': 'Место', 'номер': 'Номер', 'пункт': 'Пункт', 'факт': 'Факт', 'причин': 'Причина', 'правил': 'Правило',
    'шаг': 'Шаг', 'этап': 'Этап', 'урок': 'Урок', 'миф': 'Миф', 'способ': 'Способ', 'совет': 'Совет',
    'глав': 'Глава', 'част': 'Часть', 'случа': 'Случай', 'истори': 'История', 'верси': 'Версия', 'теори': 'Теория',
    'признак': 'Признак', 'ошибк': 'Ошибка', 'секрет': 'Секрет', 'тайн': 'Тайна', 'загадк': 'Загадка',
}
_NOUN = '|'.join(sorted(_CHAPTER_NOUNS, key=len, reverse=True))
_LEAD = (r'(?:(?:итак|и|а|ну|так|вот|теперь|наконец|дальше|далее|следующ\w+|переходим\s+к|двигаемся\s+к|на|в|под|с)'
         r'[,\s]+){0,3}')
_NUM = r'(?:\d{1,3}(?:-?(?:е|й|я|м|го|ое|ая|ья|ий|ой))?|[а-яё]+(?:\s+[а-яё]+){0,2})'
_START = r'(?:(?<=[.!?…])\s+|\A|\n\s*)'
_CHAPTER_AFTER = re.compile(
    _START + _LEAD + r'(?P<noun>(?:' + _NOUN + r')\w*)\s+(?P<mark>№\s*|номер\s+|#\s*)?(?P<num>' + _NUM + r')\b', re.I)
_CHAPTER_BEFORE = re.compile(
    _START + _LEAD + r'(?P<num>' + _NUM + r')\s+(?P<noun>(?:' + _NOUN + r')\w*)\b', re.I)


def _chapter_number(raw, *, cardinal_ok, whole=False):
    """Number announced by `raw`: digits, or number words; plain cardinals only with an explicit "номер"/"№".

    whole=True demands that every word belongs to the number (no filler words before the noun)."""
    from .voice_numbers import FORMS, value
    raw = raw.strip().casefold().replace('ё', 'е')
    digits = re.fullmatch(r'(\d{1,3})(?:-?[а-я]{1,3})?', raw)
    if digits:
        number = int(digits[1])
    else:
        words = raw.split()
        number = None
        # Longest leading run of number words, e.g. "двадцать пятое"; anything after it is ordinary narration.
        for size in ((len(words),) if whole else range(len(words), 0, -1)):
            parsed = value(words[:size])
            if parsed is None or parsed != int(parsed):
                continue
            if cardinal_ok or FORMS.get(words[size - 1], (0, False))[1]:
                number = int(parsed)
                break
    return number if number and 1 <= number <= 100 else None


def chapter_label(quote):
    """Return ('Место 10', position) when the fragment announces a numbered part, else None.

    Only an announcement at the start of a sentence counts, so "Это место известно" or
    "Один из способов" are never taken for chapters. Works for any niche and any topic.
    """
    best = None
    for pattern in (_CHAPTER_BEFORE, _CHAPTER_AFTER):
        for match in pattern.finditer(quote):
            stem = next((s for s in _CHAPTER_NOUNS if match['noun'].casefold().startswith(s)), None)
            if stem is None:
                continue
            raw = match['num']
            if pattern is _CHAPTER_BEFORE:
                # "Это третье место" has a filler word and is skipped; only the number itself may precede the noun.
                number = _chapter_number(raw, cardinal_ok=False, whole=True)
            else:
                number = _chapter_number(raw, cardinal_ok=bool(match['mark']) or stem == 'номер')
            if number is None:
                continue
            label = f'{_CHAPTER_NOUNS[stem]} {number}'
            position = match.start('noun') if pattern is _CHAPTER_AFTER else match.start('num')
            if best is None or position < best[1]:
                best = (label, position)
        if best:
            break
    return best


def _ai_names(service, fragments):
    """Named people and places found by one cheap DeepSeek pass; empty when there is no key or on any failure."""
    try:
        from . import montage_title_ai
        from .material_search import ai_stock
        key = ai_stock.api_key(service)
        if not key or not fragments:
            return {}
        sdk = ai_stock.make_sdk(key)
        try:
            found, _ = montage_title_ai.extract(sdk, fragments, _specific, root=service.root)
        finally:
            sdk.close()
        return found
    except Exception as error:
        log.warning('Caption names unavailable: %s', type(error).__name__)
        return {}


def _same_name(left, right):
    from .entity_identity import words
    a, b = set(words(left)), set(words(right))
    return bool(a and b) and (a <= b or b <= a)


def suggest(service, project_id):
    from .documentary import source_measurement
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
        if _specific(row['name']):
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
    available = []
    eligible = []
    for clip in timeline['clips']:
        cid, start = clip['edit_clip_id'], clip['start_ms']
        length = clip['base_duration_ms']
        if length < 1400:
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
        eligible.append((cid, start, length, data, quote))
    # Names of people and places that the analyzer registry does not know: one cheap pass, checked against the text.
    named = _ai_names(service, {cid: quote for cid, _, _, _, quote in eligible})
    for cid, start, length, data, quote in eligible:
        candidates = [(kind, text, subtitle, 120) for kind, text, subtitle in
                      _scene_label(data, quote, people, places)]
        for entry in named.get(cid, ()):
            if any(kind == entry['kind'] and _same_name(text, entry['text']) for kind, text, _, _ in candidates):
                continue
            if any(kind == entry['kind'] and _same_name(text, entry['text']) for kind, text in seen):
                continue
            # Close to the start of the aligned phrase, so a late mention doesn't collide with the next shot's caption.
            offset = min(round(length - 1700), 1200, max(120, round(length * max(0, entry['position']) / len(quote))))
            candidates.append((entry['kind'], entry['text'], entry['subtitle'], max(0, offset)))
        if chapter := chapter_label(quote):
            chapter_offset = min(max(0, round(length - 1700)), 150)
            chapter_end = chapter_offset + 3200
            # A name in the same fragment follows the chapter card instead of covering it.
            candidates = [(kind, text, subtitle, max(offset, chapter_end + 100))
                          for kind, text, subtitle, offset in candidates
                          if length - max(offset, chapter_end + 100) >= 1400]
            candidates.append(('documentary', chapter[0], '', chapter_offset))
        if length >= 2800:
            date = _source_date(quote)
            detail = ('date', *date) if date else None
            if not detail and (measurement := source_measurement(quote)):
                if not _SINGLE_PERSON.fullmatch(measurement[0]):
                    detail = ('measurement', measurement[0], measurement[1])
            if detail:
                kind, text, phrase_start = detail
                # Estimate placement inside the already-aligned clip from the spoken phrase.
                offset = min(round(length - 1700), max(120, round(length * phrase_start / len(quote))))
                candidates.append((kind, text, '', offset))
        if not candidates:
            continue
        cue = cues.get(cid) or {}
        aligned = (cue.get('quote') == quote and abs(cue.get('start_ms', -1) - start) < 50
                   and abs(cue.get('end_ms', -1) - (start + length)) < 50)
        for kind, text, subtitle, offset in candidates:
            duration = min(3200 if kind == 'documentary' else 3900, round(length - offset))
            available.append((kind, text, subtitle, offset, start + offset,
                              duration, cid, quote, bool(aligned)))

    suggestions = []
    details = {kind: sum(row['kind'] == kind for row in doc.get('titles', []))
               for kind in MAX_DETAIL_TITLES}
    # Chapter marks come first (a countdown must not lose a number), then names, dates and figures.
    available.sort(key=lambda entry: {'documentary': -1, 'date': 1, 'measurement': 2}.get(entry[0], 0))
    starts, chapter_spans = [], []
    for kind, text, subtitle, offset, start, duration, cid, quote, aligned in available:
        key = kind, text.casefold()
        if key in seen or (kind in details and details[kind] >= MAX_DETAIL_TITLES[kind]):
            continue
        end = start + duration
        if kind == 'documentary':
            crowded = any(abs(start - other) < 2500 for other in (s for s, _ in chapter_spans))
            busy = any(row['start_ms'] < end and start < row['end_ms'] for row in occupied)
        else:
            crowded = (any(abs(start - previous) < NAME_GAP for previous in starts)
                       or any(start < stop and begin < end for begin, stop in chapter_spans))
            busy = any(abs(row['start_ms'] - start) < NAME_GAP or
                       (row['start_ms'] < end and start < row['end_ms']) for row in occupied)
        if crowded or busy:
            continue
        title = {'id': uid(), 'kind': kind, 'text': text, 'subtitle': subtitle,
                 'clip_id': cid, 'offset_ms': offset, 'duration_ms': duration}
        if kind != 'documentary':
            title['style'] = 'motion'
        suggestions.append({'title': title, 'start_ms': start, 'quote': quote, 'voice_aligned': aligned})
        seen.add(key)
        if kind == 'documentary':
            chapter_spans.append((start, end))
        else:
            starts.append(start)
        if kind in details:
            details[kind] += 1
        if len(suggestions) >= MAX_SUGGESTIONS:
            break
    suggestions.sort(key=lambda item: item['start_ms'])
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
                if fragment and font.getlength(fragment + char) > max_width:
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


def sprite(kind, text, subtitle, size, style='classic'):
    from .montage_title_styles import font, plate, unit

    if kind != 'documentary':
        return plate(style, kind, text, subtitle, size)

    width, height = size
    scale = lambda value: max(1, round(unit(size) * value))
    font_size=scale(67)
    title_font=font('gold',font_size)
    title=text.upper()
    while title_font.getlength(title)>width*.85 and font_size>scale(22):
        font_size-=1
        title_font=font('gold',font_size)
    detail_font=_font(scale(18))
    rows=_wrap(title,title_font,round(width*.87))
    detail=_wrap(' '.join(subtitle.upper()),detail_font,round(width*.73))
    card_height=scale(85)+len(rows)*round(font_size*1.16)+len(detail)*scale(25)
    image=Image.new('RGBA',(width,card_height))
    draw=ImageDraw.Draw(image)
    for y in range(card_height):
        opacity=round(154*max(0,math.sin(math.pi*y/max(1,card_height-1)))**1.5)
        draw.line((0,y,width,y),fill=(6,14,23,opacity))
    y=scale(33)
    for row in rows:
        draw.text((width//2,y),row,font=title_font,anchor='mt',fill='#F2F2E9',
                  stroke_width=scale(1),stroke_fill=(15,28,41,163))
        y+=round(font_size*1.16)
    for row in detail:
        draw.text((width//2,y+scale(9)),row,font=detail_font,anchor='mt',fill='#CBD4DE')
        y+=scale(25)
    return image,0,min(height-card_height,round(height*.57))


def _art(kind, text, subtitle, style, size):
    from .montage_title_styles import layers

    if kind == 'documentary':
        base, x, y = sprite(kind, text, subtitle, size, style)
        return base, None, x, y
    return layers(style, kind, text, subtitle, size)


def _animation(kind, style):
    from .montage_title_styles import ANIMATIONS
    return ANIMATIONS['documentary' if kind == 'documentary' else style]


def _png(image):
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return 'data:image/png;base64,' + b64encode(buffer.getvalue()).decode('ascii')


@lru_cache(maxsize=96)
def _preview(kind, text, subtitle, style, size, sample):
    base, ink, x, y = _art(kind, text, subtitle, style, size)
    image = Image.alpha_composite(base, ink) if ink is not None else base
    result = {'image': _png(image), 'x': x, 'y': y, 'animation': _animation(kind, style)}
    if ink is not None and not sample:
        result.update(base=_png(base), ink=_png(ink))
    return result


def preview(data):
    size = data.get('width', 1280), data.get('height', 720)
    if size not in ((640, 360), (1280, 720), (1920, 1080), (1080, 1920)):
        raise DomainError('Недопустимый размер предпросмотра подписи.')
    return _preview(*appearance(data), title_style(data), tuple(map(int, size)), data.get('sample') is True)


class Motion(NamedTuple):
    opacity: float
    x: float
    y: float
    width: float
    height: float
    ink_width: float
    ink_opacity: float
    frame_x: float


def motion(title, time_ms):
    duration_in, duration_out, tracks = _animation(title['kind'], title_style(title))
    start, end = title['start_ms'], title['end_ms']
    length = end - start
    entering = max(0., min(1., (time_ms - start) / min(duration_in, length * .4)))
    leaving = max(0., min(1., (end - time_ms) / min(duration_out, length * .25)))
    clocks = {'enter': entering, 'leave': leaving, 'phase': min(entering, leaving)}
    pose = Motion(1, 0, 0, 1, 1, 1, 1, 0)._asdict()
    for property_name, (clock, easing, first, last, delay) in tracks.items():
        t = max(0., min(1., (clocks[clock] - delay) / (1 - delay)))
        if easing == 'out':
            t = 1 - (1 - t) ** 2
        elif easing == 'in':
            t *= t
        elif easing == 'smooth':
            t = t * t * (3 - 2 * t)
        pose[property_name] = first + (last - first) * t
    return Motion(**pose)


def _blur_glass(result, x, y, width, height, opacity, unit, cp):
    import numpy as np
    from .components import cpu_render
    if cpu_render.get():
        from PIL import ImageFilter
    else:
        from cupyx.scipy.ndimage import gaussian_filter

    sigma = 6.0 * unit
    border = round(3 * sigma)
    left, top = max(0, x-border), max(0, y-border)
    region = result[top:y+height+border, left:x+width+border].astype(cp.float32)
    if cpu_render.get():
        blurred = np.asarray(Image.fromarray(region.astype(np.uint8)).filter(ImageFilter.GaussianBlur(sigma)), dtype=np.float32)
    else:
        blurred = gaussian_filter(region, (sigma, sigma, 0), mode='nearest', truncate=3)
    mask = _glass_mask(width, height, round(23 * unit))
    alpha = cp.asarray(np.asarray(mask))[:, :, None] * (opacity / 255)
    section = result[y:y+height, x:x+width]
    backdrop = blurred[y-top:y-top+height, x-left:x-left+width]
    section[...] = cp.rint(section + (backdrop - section) * alpha).astype(cp.uint8)


@lru_cache(maxsize=24)
def _glass_mask(width, height, radius):
    mask = Image.new('L', (width * 2, height * 2))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width-1, mask.height-1), radius=radius * 2, fill=255)
    return mask.resize((width, height), Image.Resampling.LANCZOS)


def _blend_plate(result, art, x, y, opacity, width, height, cp):
    if not opacity or width <= 0 or height <= 0:
        return
    left, top = max(0, x), max(0, y)
    right, bottom = min(result.shape[1], x + width), min(result.shape[0], y + height)
    if right <= left or bottom <= top:
        return
    section = result[top:bottom, left:right]
    art = art[top-y:bottom-y, left-x:right-x]
    alpha = art[:, :, 3:4].astype(cp.float32) * (opacity / 255)
    section[...] = cp.rint(section + (art[:, :, :3] - section.astype(cp.float32)) * alpha).astype(cp.uint8)


class TitleOverlay:
    """Blend just the active plate with the same artwork and motion as the browser."""

    def __init__(self, titles, timeline, size):
        self.titles = resolve(titles, timeline)
        self.starts = [t['start_ms'] for t in self.titles]
        self.size = size
        self.cached = {}

    def boxes(self, start, end):
        """Places of the plaques standing on the screen between two moments: (left, top, right, bottom)."""
        result = []
        for title in self.titles:
            if title['start_ms'] < end and title['end_ms'] > start:
                art, x, y = sprite(title['kind'], title['text'], title['subtitle'], self.size, title_style(title))
                x, y = plaque_origin(title, x, y, *art.size, self.size)
                result.append((x, y, x + art.width, y + art.height))
        return result

    def paint(self, frame, time_ms):
        index = bisect_right(self.starts, time_ms) - 1
        while index >= 0 and time_ms >= self.titles[index]['end_ms']:
            index -= 1
        if index < 0:
            return frame
        title = self.titles[index]
        pose = motion(title, time_ms)
        if pose.opacity <= 0:
            return frame
        import numpy as np
        from .gpu_pixels import cuda
        from .montage_title_styles import unit

        from .components import cpu_render
        cp = np if cpu_render.get() else cuda()
        style = title_style(title)
        if index not in self.cached:
            base, ink, x, y = _art(title['kind'], title['text'], title['subtitle'], style, self.size)
            self.cached.clear()
            self.cached[index] = cp.asarray(np.asarray(base)), cp.asarray(np.asarray(ink)) if ink else None, x, y
        art, ink, x, y = self.cached[index]
        scale = unit(self.size)
        height, width = art.shape[:2]
        x, y = plaque_origin(title, x, y, width, height, self.size)
        x += math.floor(pose.x * scale + pose.frame_x * self.size[0] + .5)
        y = min(y + math.floor(pose.y * scale + .5), self.size[1] - height)
        result = (np.array(frame) if cpu_render.get() else
                  frame.copy() if isinstance(frame, cp.ndarray) else cp.asarray(np.asarray(frame)))
        if style == 'glass' and title['kind'] != 'documentary':
            _blur_glass(result, x, y, width, height, pose.opacity, scale, cp)
        _blend_plate(result, art, x, y, pose.opacity, int(width * pose.width), int(height * pose.height), cp)
        if ink is not None:
            _blend_plate(result, ink, x, y, pose.opacity * pose.ink_opacity, int(width * pose.ink_width), height, cp)
        return Image.fromarray(result) if cpu_render.get() else result
