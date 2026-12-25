"""Subtitles in the picture: words of the story on the clock of the voice recording.

The document keeps words with their time inside the recording, so cutting clips never moves them.
Grouping and geometry are repeated in montage-captions.mjs; tests compare the two.
"""
from bisect import bisect_right
from functools import lru_cache
import math
import re

from PIL import Image, ImageDraw, ImageFont

from .domain import DomainError
from .montage_title_styles import FONTS, SS, unit

STYLES = ('outline', 'plate', 'accent', 'words')
SIZES = {'small': 28, 'medium': 34, 'large': 42}
PLACES = ('bottom', 'middle', 'top')
MAX_WORDS = 40_000
MAX_WORD = 60
PAUSE_MS, LINGER_MS, BLINK_MS = 700, 400, 300
MIN_CUE_MS = 1000 / 24
ACCENT = '#ffd44d'
ACOUSTIC = ('exact', 'fuzzy', 'compound', 'normalized_group')
_END = re.compile(r'[.!?…]+[»”")]*$')
_SOFT = re.compile(r'(?:[,;:]|[—–-])[»”")]*$')
_AFTER = re.compile(r'[.,!?…:;%»”")°€$]*')
_BEFORE = re.compile(r'[«“„"(№$#]*$')


# --- words -------------------------------------------------------------------------------------------------

def words_from(asr, story):
    """[[start_ms, end_ms, text]] inside the recording. The spelling is taken from the story when it is what was read."""
    from .voice_alignment import align_words
    heard = [[w['start'], w['end'], w['word'].strip()] for part in asr['segments'] for w in part['words'] if w['word'].strip()]
    rows = heard
    if story and story.strip():
        reference, spoken = align_words(story, asr)
        matched = sum(word['method'] in ACOUSTIC for word in reference)
        if matched >= .6 * max(1, len(spoken)):
            rows = _story_rows(story, reference)
    result, last = [], 0
    for start, end, text in rows:
        start = max(last, round(start * 1000))
        end = max(start + 1, round(end * 1000))
        result.append([start, end, text[:MAX_WORD]])
        last = start
    if not result:
        raise DomainError('В озвучке не удалось разобрать слова.')
    return result


def _story_rows(story, words):
    _fill_gaps(words)
    rows, tail, kept = [], '', None
    for index, word in enumerate(words):
        if word['start'] is None or word['method'] == 'interpolated' and word['end'] - word['start'] < .04:
            continue                                        # written in the story, but not read aloud
        before = story[words[index - 1]['char_end'] if index else 0:word['char_start']]
        after = story[word['char_end']:words[index + 1]['char_start'] if index + 1 < len(words) else len(story)]
        ending = _AFTER.match(after).group()
        if kept is not None and kept == index - 1 and not re.search(r'\s', before):      # «20th», «и/или»: one written word
            rows[-1][2] = rows[-1][2][:len(rows[-1][2]) - len(tail)] + before + word['text'] + ending
            rows[-1][1], tail, kept = word['end'], ending, index
            continue
        text = _BEFORE.search(before).group() + word['text'] + ending
        if re.search(r'\s[—–-]\s', after):
            text, ending = text + ' —', ending + ' —'
        rows.append([word['start'], word['end'], text])
        tail, kept = ending, index
    # Words of one number share its time: they are spoken one after another.
    index = 0
    while index < len(rows):
        end = index + 1
        while end < len(rows) and rows[end][:2] == rows[index][:2]:
            end += 1
        if end - index > 1:
            start, step = rows[index][0], (rows[index][1] - rows[index][0]) / (end - index)
            for n in range(index, end):
                rows[n][:2] = start + step * (n - index), start + step * (n - index + 1)
        index = end
    return rows


def _fill_gaps(words):
    """A number heard differently has no time of its own: it takes the pause between its neighbours."""
    index = 0
    while index < len(words):
        end = index
        while end < len(words) and words[end]['start'] is None:
            end += 1
        if 0 < index < end < len(words) and end - index <= 12:
            left, right = words[index - 1]['end'], words[end]['start']
            step = (right - left) / (end - index)
            if .1 <= step <= 3:
                for n in range(index, end):
                    words[n].update(start=left + step * (n - index), end=left + step * (n - index + 1))
        index = max(end, index + 1)


def validate(value):
    if value is None:
        return None
    words = value.get('words') if isinstance(value, dict) else None
    if (not isinstance(words, list) or len(words) > MAX_WORDS or value.get('style') not in STYLES
            or value.get('size') not in SIZES or value.get('place') not in PLACES
            or not isinstance(value.get('asset_id'), str) or len(value['asset_id']) > 100):
        raise DomainError('Недопустимые субтитры.')
    result, last = [], 0
    for row in words:
        if (not isinstance(row, list) or len(row) != 3 or any(type(n) not in (int, float) or not math.isfinite(n) for n in row[:2])
                or not last <= row[0] < row[1] <= 86_400_000 or not isinstance(row[2], str)
                or not 0 < len(row[2].strip()) <= MAX_WORD or any(ord(char) < 32 for char in row[2])):
            raise DomainError('Недопустимые субтитры.')
        result.append([row[0], row[1], row[2].strip()])
        last = row[0]
    return {'enabled': value.get('enabled') is not False, 'style': value['style'], 'size': value['size'],
            'place': value['place'], 'asset_id': value['asset_id'], 'words': result}


# --- cues: the same rules as in montage-captions.mjs ----------------------------------------------------------

def limits(style, portrait):
    """(letters in a row, rows, words)."""
    if style == 'words':
        return (12 if portrait else 18), 1, 3
    return (22 if portrait else 42), 2, 99


def group(words, style, portrait):
    """[{start, end, first, rows: [[text]]}]: whole phrases, cut into even parts where they are too long."""
    row_limit, row_count, word_limit = limits(style, portrait)
    room = row_limit * row_count
    cues, first = [], 0
    for index, word in enumerate(words):
        last = index + 1 == len(words)
        if last or _END.search(word[2]) or words[index + 1][0] - word[1] > PAUSE_MS:
            _cut(words, first, index + 1, room, word_limit, cues)
            first = index + 1
    for index, cue in enumerate(cues):
        after = cues[index + 1]['start'] if index + 1 < len(cues) else math.inf
        end = cue['end'] + LINGER_MS
        cue['end'] = max(cue['start'] + 1, after if after - end < BLINK_MS else end)       # no blinking between phrases
        cue['rows'] = _rows([word[2] for word in words[cue['first']:cue.pop('stop')]], row_limit, row_count)
    return cues


def _cut(words, first, stop, room, word_limit, cues):
    sizes = [len(word[2]) for word in words[first:stop]]
    total = sum(sizes) + len(sizes) - 1
    parts = max(-(-total // room), -(-len(sizes) // word_limit))
    target = total / parts
    begin, length, made = 0, 0, 1
    for n, size in enumerate(sizes):
        grown = length + size + (1 if n > begin else 0)
        soft = parts > 1 and n > begin and length >= target * .6 and _SOFT.search(words[first + n - 1][2])
        if n > begin and (grown > room or n - begin >= word_limit or soft
                          or made < parts and 2 * length + size >= 2 * target):
            cues.append(_cue(words, first + begin, first + n))
            begin, grown, made = n, size, made + 1
        length = grown
    cues.append(_cue(words, first + begin, stop))


def _cue(words, first, stop):
    return {'start': words[first][0], 'end': words[stop - 1][1], 'first': first, 'stop': stop}


def _rows(texts, row_limit, row_count):
    total = sum(map(len, texts)) + len(texts) - 1
    if row_count == 1 or total <= row_limit or len(texts) < 2:
        return [texts]
    best, cut, top = math.inf, 1, -1
    for n in range(1, len(texts)):
        top += len(texts[n - 1]) + 1
        widest = max(top, total - top - 1)
        if widest < best:
            best, cut = widest, n
    return [texts[:cut], texts[cut:]]


def resolve(document, timeline):
    """Cues on the clock of the montage; nothing if the voice has been replaced or switched off."""
    captions = document.get('captions')
    if not captions or not captions.get('enabled', True):
        return []
    voice = next((a for a in timeline['audio_tracks'] if a['role'] == 'voice' and a.get('enabled', True)), None)
    if not voice or voice['asset_id'] != captions['asset_id']:
        return []
    settings = document.get('export_settings') or {}
    shift = voice.get('offset_ms', 0) - voice['trim_in_ms']
    low, high = voice.get('offset_ms', 0), min(timeline['duration_ms'], voice['trim_out_ms'] + shift)
    result = []
    for cue in group(captions['words'], captions['style'], settings.get('height', 1080) > settings.get('width', 1920)):
        start, end = max(low, cue['start'] + shift), min(high, cue['end'] + shift)
        if end - start >= MIN_CUE_MS:
            times = [word[0] + shift for word in captions['words'][cue['first']:cue['first'] + sum(map(len, cue['rows']))]]
            result.append({'start_ms': start, 'end_ms': end, 'rows': cue['rows'], 'times': times})
    return result


# --- picture ------------------------------------------------------------------------------------------------

@lru_cache(maxsize=16)
def _font(size, face):
    font = ImageFont.truetype(str(FONTS / 'golos-text.ttf'), size)
    font.set_variation_by_name(face)
    return font


def font_size(style, size, frame):
    base = SIZES[size] * (frame[0] / 590 if frame[1] > frame[0] else unit(frame))
    return base * (1.5 if style == 'words' else 1)


def sprite(rows, style, size, frame, active=-1):
    """RGBA picture of one cue; active is the number of the word being said."""
    face = 'Black' if style == 'words' else 'Bold'
    height = max(8, round(font_size(style, size, frame) * SS))
    lines = [' '.join(row) for row in rows]
    font = _font(height, face)
    widest, room = max(map(font.getlength, lines)), frame[0] * .92 * SS
    if widest > room:
        height = max(8, math.floor(height * room / widest))
        font = _font(height, face)
        widest = max(map(font.getlength, lines))
    stroke = 0 if style == 'plate' else max(1, round(height * .09))
    pad_x, pad_y = (round(height * .5), round(height * .28)) if style == 'plate' else (stroke + 2, stroke + 2)
    line = round(height * 1.26)
    image = Image.new('RGBA', (math.ceil(widest) + 2 * pad_x, line * len(rows) + 2 * pad_y))
    draw = ImageDraw.Draw(image)
    if style == 'plate':
        draw.rounded_rectangle((0, 0, image.width - 1, image.height - 1), radius=round(height * .3), fill=(11, 15, 22, 199))
    places, number = [], 0
    for index, row in enumerate(rows):
        x, y = (image.width - font.getlength(lines[index])) / 2, pad_y + line * index + height * .98
        for n, text in enumerate(row):
            places.append((x + font.getlength(' '.join(row[:n]) + ' ') if n else x, y, text, number == active))
            number += 1
    if stroke:
        for x, y, text, _ in places:
            draw.text((x, y), text, font=font, anchor='ls', fill='#0b0f16', stroke_width=stroke, stroke_fill='#0b0f16')
    for x, y, text, now in places:
        draw.text((x, y), text, font=font, anchor='ls', fill=ACCENT if now else '#ffffff')
    return image.resize((max(1, image.width // SS), max(1, image.height // SS)), Image.Resampling.LANCZOS)


def origin(width, height, frame, place, plaques=()):
    """Bottom centre by default; a plaque standing there lifts the subtitles above itself."""
    portrait = frame[1] > frame[0]
    x = (frame[0] - width) // 2
    if place == 'middle':
        return x, (frame[1] - height) // 2
    if place == 'top':
        return x, round(frame[1] * (.12 if portrait else .06))
    y = round(frame[1] * (.8 if portrait else .94)) - height
    gap = round(frame[1] * .012)
    for left, top, right, bottom in sorted(plaques, key=lambda box: -box[1]):
        if left < x + width and x < right and top < y + height + gap and y - gap < bottom and top - gap - height >= 0:
            y = top - gap - height
    return x, y


class CaptionOverlay:
    def __init__(self, document, timeline, size, titles=None):
        """titles: TitleOverlay, asked for the plaques standing on the screen together with a cue."""
        self.cues = resolve(document, timeline)
        self.starts = [cue['start_ms'] for cue in self.cues]
        self.look, self.size, self.titles = document.get('captions') or {}, size, titles
        self.key = self.art = None

    def paint(self, frame, time_ms):
        index = bisect_right(self.starts, time_ms) - 1
        if index < 0 or time_ms >= self.cues[index]['end_ms']:
            return frame
        import numpy as np
        from .components import cpu_render
        from .gpu_pixels import cuda
        from .montage_titles import _blend_plate
        cp, cue, style = np if cpu_render.get() else cuda(), self.cues[index], self.look['style']
        active = max(0, bisect_right(cue['times'], time_ms) - 1) if style == 'accent' else -1
        if self.key != (index, active):
            image = sprite(cue['rows'], style, self.look['size'], self.size, active)
            boxes = self.titles.boxes(cue['start_ms'], cue['end_ms']) if self.titles else ()
            self.key = index, active
            self.art = (cp.asarray(np.asarray(image)), *origin(*image.size, self.size, self.look['place'], boxes))
        art, x, y = self.art
        result = (np.array(frame) if cpu_render.get() else
                  frame.copy() if isinstance(frame, cp.ndarray) else cp.asarray(np.asarray(frame)))
        _blend_plate(result, art, x, y, 1, art.shape[1], art.shape[0], cp)
        return Image.fromarray(result) if cpu_render.get() else result
