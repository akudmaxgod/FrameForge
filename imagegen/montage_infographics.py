"""Animated infographics of the montage: a running number, a share, a comparison, a line of dates.

The artwork is painted here once as a short strip of frames; the browser and the export show the same strip.
Automatic suggestions only use numbers that are really written in the script.
"""
from bisect import bisect_right
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
import logging
import math
import re
from typing import List, Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field

from .db import uid
from .domain import DomainError
from .montage_marks import KINDS as MARKS

log = logging.getLogger(__name__)
KINDS = ('number', 'share', 'compare', 'timeline')
LOOKS = ('night', 'paper', 'clear')
MAX_GRAPHICS = 60
MAX_SUGGESTIONS = 16
STEP = 1000 / 24
FRAMES = 30
LEAVE = 280
SS = 2
_ID = re.compile(r'[A-Za-z0-9_-]{1,100}')


# --- document ---------------------------------------------------------------------------------------------------

def _figure(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1e12:
        raise DomainError('Число инфографики должно быть от 0 до 1 000 000 000 000.')
    return int(value) if value == int(value) else round(float(value), 2)


def content(data):
    """The part of an infographic that defines the picture."""
    from .montage_titles import clean_text
    if isinstance(data, dict) and data.get('kind') in MARKS:
        from .montage_marks import content as mark
        return mark(data)
    if isinstance(data, dict) and data.get('kind') == 'collage':
        from .montage_collage import content as collage
        return collage(data)
    if not isinstance(data, dict) or data.get('kind') not in KINDS:
        raise DomainError('Выберите вид инфографики.')
    if data.get('look', 'night') not in LOOKS:
        raise DomainError('Выберите оформление инфографики.')
    kind, rows = data['kind'], data.get('values')
    low, high = (1, 1) if kind in ('number', 'share') else (2, 5)
    if not isinstance(rows, list) or not low <= len(rows) <= high or not all(isinstance(row, dict) for row in rows):
        raise DomainError('Для сравнения и ленты дат нужно от 2 до 5 строк.' if low == 2 else 'Нужно одно число.')
    values = []
    for row in rows:
        if kind == 'timeline':
            values.append({'label': clean_text(row.get('label', ''), 18, required=True),
                           'text': clean_text(row.get('text', ''), 60)})
        else:
            item = {'value': _figure(row.get('value'))}
            if kind == 'share' and item['value'] > 100:
                raise DomainError('Доля не может быть больше 100 %.')
            if kind == 'compare':
                item['label'] = clean_text(row.get('label', ''), 40, required=True)
            values.append(item)
    if kind == 'compare' and not any(row['value'] for row in values):
        raise DomainError('Для сравнения нужно хотя бы одно число больше нуля.')
    return {'kind': kind, 'look': data.get('look', 'night'), 'title': clean_text(data.get('title', ''), 70),
            'unit': '' if kind in ('share', 'timeline') else clean_text(data.get('unit', ''), 24), 'values': values}


def validate_graphics(rows):
    from .montage_sounds import sound_name
    from .montage_titles import milliseconds, plaque_position
    if not isinstance(rows, list) or len(rows) > MAX_GRAPHICS:
        raise DomainError(f'Допускается до {MAX_GRAPHICS} инфографик в одном монтаже.')
    result, used = [], set()
    for row in rows:
        item = content(row)
        identity = row.get('id')
        if not isinstance(identity, str) or not _ID.fullmatch(identity) or identity in used:
            raise DomainError('Некорректный идентификатор инфографики.')
        used.add(identity)
        item.update(id=identity, duration_ms=milliseconds(row.get('duration_ms'), 1500, 15_000))
        clip_id = row.get('clip_id')
        if clip_id is not None:
            if not isinstance(clip_id, str) or not _ID.fullmatch(clip_id):
                raise DomainError('Некорректная привязка инфографики к клипу.')
            item.update(clip_id=clip_id, offset_ms=milliseconds(row.get('offset_ms', 0)))
        else:
            item['start_ms'] = milliseconds(row.get('start_ms'))
        if (position := plaque_position(row.get('position'))) is not None:
            item['position'] = position
        if (sound := sound_name(row.get('sound'))) is not None:
            item['sound'] = sound
        if row.get('automatic'):
            item['automatic'] = True
        result.append(item)
    return result


def resolve(rows, timeline):
    """Unlike a caption, a panel may stay on screen over the next shots. A mark points at one picture and leaves with it."""
    clips = {clip['edit_clip_id']: clip for clip in timeline['clips']}
    result = []
    for row in rows:
        limit = timeline['duration_ms']
        if row.get('clip_id'):
            clip = clips.get(row['clip_id'])
            if not clip:
                continue
            start = clip['start_ms'] + row.get('offset_ms', 0)
            if row['kind'] in MARKS:
                limit = min(limit, clip.get('base_end_ms', clip['start_ms'] + clip['base_duration_ms']))
        else:
            start = row['start_ms']
        end = min(limit, start + row['duration_ms'])
        if end - start >= STEP:
            result.append({**row, 'start_ms': start, 'end_ms': end})
    return sorted(result, key=lambda row: row['start_ms'])


def pose(row, time_ms):
    """(frame of the strip, opacity, downward shift in 720p units)."""
    entered, left = time_ms - row['start_ms'], row['end_ms'] - time_ms
    opacity = max(0., min(1., entered / 200, left / min(LEAVE, (row['end_ms'] - row['start_ms']) / 4)))
    settle = max(0., 1 - entered / 360)
    return max(0, min(FRAMES - 1, math.floor(entered / STEP + 1e-6))), opacity, 26 * settle * settle


# --- artwork ----------------------------------------------------------------------------------------------------

_LOOK = {
    'night': {'panel': (13, 19, 33, 228), 'edge': (255, 255, 255, 44), 'ink': '#F5F8FF', 'soft': '#AFBCD4',
              'rail': (255, 255, 255, 34), 'stroke': None,
              'accent': ('#7CD4FF', '#FFC46B', '#B9A2FF', '#7FE3B0', '#FF9A8F')},
    'paper': {'panel': (247, 242, 230, 242), 'edge': (120, 98, 60, 70), 'ink': '#1D2430', 'soft': '#5C6270',
              'rail': (40, 40, 40, 32), 'stroke': None,
              'accent': ('#BF452E', '#2C6C8E', '#B8841D', '#4B7A48', '#775799')},
    'clear': {'panel': None, 'edge': None, 'ink': '#FFFFFF', 'soft': '#E6ECF7',
              'rail': (255, 255, 255, 80), 'stroke': (8, 12, 20, 215),
              'accent': ('#8ADBFF', '#FFCB7A', '#C6B4FF', '#8FEBBD', '#FFAAA0')},
}


def spoken_number(value, decimals=None):
    """12000 -> "12 000", 3.5 -> "3,5"; the thousands space never breaks a line."""
    if decimals is None:
        decimals = max(0, -Decimal(str(value)).as_tuple().exponent) if value != int(value) else 0
    text = f'{value:.{decimals}f}'
    whole, _, rest = text.partition('.')
    if len(whole) > 4:
        whole = f'{int(whole):,}'.replace(',', '\u00a0')
    return whole + (',' + rest if rest else '')


def _ease(value):
    value = max(0., min(1., value))
    return 1 - (1 - value) ** 3


def _font(size, face='Black'):
    from .montage_title_styles import font
    return font('motion', max(1, size), face)


class _Painter:
    """Lays out once for the final state, so the panel never jumps while its numbers run."""

    def __init__(self, item, scale, available):
        self.item, self.look = item, _LOOK[item['look']]
        self.s = lambda value: max(1, round(value * scale * SS))
        self.available = available * SS
        self.pad = self.s(30) if self.look['panel'] else self.s(10)
        self.size, self.paint = getattr(self, '_' + item['kind'])()

    def wrap(self, text, font, width, limit):
        from .montage_titles import _wrap
        rows = _wrap(text, font, width)
        if len(rows) > limit:
            rows = rows[:limit]
            rows[-1] = rows[-1].rstrip(' ,.;:') + '…'
        return rows

    def text(self, draw, at, value, font, fill, anchor='la', opacity=1.):
        from PIL import ImageColor
        color = (*ImageColor.getrgb(fill)[:3], round(255 * max(0., min(1., opacity))))
        stroke = self.look['stroke']
        extra = {} if not stroke else {'stroke_width': self.s(1.6), 'stroke_fill': (*stroke[:3], round(stroke[3] * opacity))}
        draw.text(at, value, font=font, fill=color, anchor=anchor, **extra)

    def head(self, width):
        font = _font(self.s(22), 'Medium')
        rows = self.wrap(self.item['title'], font, width, 2) if self.item['title'] else []
        return font, rows, len(rows) * self.s(29) + (self.s(12) if rows else 0)

    def headline(self, draw, font, rows, x, y, t):
        for row in rows:
            self.text(draw, (x, y), row, font, self.look['soft'], opacity=_ease(t * 3))
            y += self.s(29)

    def frame(self, t):
        width, height = self.size
        image = Image.new('RGBA', (width, height))
        draw = ImageDraw.Draw(image)
        if self.look['panel']:
            draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=self.s(18), fill=self.look['panel'],
                                   outline=self.look['edge'], width=self.s(1.2))
        # Painted apart and then composited: Pillow would otherwise cut half-transparent strokes out of the panel.
        layer = Image.new('RGBA', image.size)
        self.paint(ImageDraw.Draw(layer), t)
        image = Image.alpha_composite(image, layer)
        return image.resize((max(1, width // SS), max(1, height // SS)), Image.Resampling.LANCZOS)

    def _number(self):
        s, item = self.s, self.item
        final = item['values'][0]['value']
        decimals = max(0, -Decimal(str(final)).as_tuple().exponent) if final != int(final) else 0
        limit = self.available - 2 * self.pad
        size, unit_font = s(96), _font(s(34), 'Bold')
        unit_width = unit_font.getlength(item['unit']) + s(16) if item['unit'] else 0
        beside = unit_width <= s(230)
        while _font(size).getlength(spoken_number(final, decimals)) + (unit_width if beside else 0) > limit and size > s(30):
            size -= s(3)
        big = _font(size)
        number_width = round(big.getlength(spoken_number(final, decimals)))
        unit_rows = [] if beside or not item['unit'] else self.wrap(item['unit'], unit_font, limit, 1)
        body = number_width + (unit_width if beside else 0)
        if unit_rows:
            body = max(body, unit_font.getlength(unit_rows[0]))
        body = round(max(body, min(limit, s(250))))
        font, rows, top = self.head(max(body, min(limit, s(420))))
        body = round(max([body, *(font.getlength(row) for row in rows)]))
        line = round(size * .86)
        height = self.pad * 2 + top + line + (s(46) if unit_rows else 0) + s(24)

        def paint(draw, t):
            x, y = self.pad, self.pad
            self.headline(draw, font, rows, x, y, t)
            y += top
            run = _ease(t * 1.06)
            self.text(draw, (x, y + line), spoken_number(final * run if run < 1 else final, decimals), big,
                      self.look['accent'][0], 'ls')
            if beside and item['unit']:
                self.text(draw, (x + number_width + s(16), y + line), item['unit'], unit_font, self.look['ink'], 'ls',
                          _ease(t * 2.4 - .8))
            y += line
            for row in unit_rows:
                self.text(draw, (x, y + s(4)), row, unit_font, self.look['ink'], opacity=_ease(t * 2.4 - .8))
                y += s(46)
            reach = round(body * _ease(t * 1.2))
            draw.rounded_rectangle((x, y + s(17), x + max(s(5), reach), y + s(21)), radius=s(2), fill=self.look['accent'][0])
        return (body + 2 * self.pad, height), paint

    def _share(self):
        s = self.s
        final = self.item['values'][0]['value']
        disc, gap = s(196), s(28)
        font = _font(s(27), 'Bold')
        room = min(s(340), self.available - 2 * self.pad - disc - gap)
        rows = self.wrap(self.item['title'], font, room, 4) if self.item['title'] else []
        words = round(max((font.getlength(row) for row in rows), default=0))
        width = 2 * self.pad + disc + (gap + words if rows else 0)
        decimals = 0 if final == int(final) else 1
        big = _font(s(50 if decimals == 0 else 40))

        def paint(draw, t):
            x, y, run = self.pad, self.pad, _ease(t * 1.06)
            box, ring = (x, y, x + disc, y + disc), s(24)
            draw.arc(box, 0, 360, fill=self.look['rail'], width=ring)
            angle = 360 * final / 100 * run
            if angle > .5:
                draw.arc(box, -90, -90 + angle, fill=self.look['accent'][0], width=ring)
            self.text(draw, (x + disc // 2, y + disc // 2), spoken_number(final * run if run < 1 else final, decimals) + '%',
                      big, self.look['ink'], 'mm')
            top = y + (disc - len(rows) * s(35)) // 2
            for index, row in enumerate(rows):
                self.text(draw, (x + disc + gap, top + index * s(35)), row, font, self.look['ink'],
                          opacity=_ease(t * 2.4 - .4 - .15 * index))
        return (width, 2 * self.pad + disc), paint

    def _compare(self):
        s, item = self.s, self.item
        inner = min(s(620), self.available - 2 * self.pad)
        font, rows, top = self.head(inner)
        name, figure = _font(s(22), 'Medium'), _font(s(25))
        unit = ' ' + item['unit'] if item['unit'] else ''
        values = item['values']
        tail = round(max(figure.getlength(spoken_number(row['value']) + unit) for row in values)) + s(16)
        bar, best, pitch = max(s(120), inner - tail), max(row['value'] for row in values), s(72)

        def paint(draw, t):
            x, y = self.pad, self.pad
            self.headline(draw, font, rows, x, y, t)
            y += top
            for index, row in enumerate(values):
                run = _ease(t * 1.5 - .16 * index)
                accent = self.look['accent'][index]
                label = self.wrap(row['label'], name, inner, 1)[0]
                self.text(draw, (x, y), label, name, self.look['ink'], opacity=_ease(t * 3 - .3 * index))
                y0 = y + s(31)
                draw.rounded_rectangle((x, y0, x + bar, y0 + s(24)), radius=s(12), fill=self.look['rail'])
                reach = round(bar * row['value'] / best * run)
                if reach >= s(4):
                    draw.rounded_rectangle((x, y0, x + max(s(24), reach), y0 + s(24)), radius=s(12), fill=accent)
                decimals = max(0, -Decimal(str(row['value'])).as_tuple().exponent) if row['value'] != int(row['value']) else 0
                shown = spoken_number(row['value'] * run if run < 1 else row['value'], decimals)
                self.text(draw, (x + bar + s(14), y0 + s(12)), shown + unit, figure, self.look['ink'], 'lm',
                          _ease(t * 3 - .3 * index))
                y += pitch
        return (inner + 2 * self.pad, 2 * self.pad + top + pitch * len(values) - s(17)), paint

    def _timeline(self):
        s, values = self.s, self.item['values']
        column = min(s(236), (self.available - 2 * self.pad) // len(values))
        inner = column * len(values)
        font, rows, top = self.head(inner)
        size = s(38)
        while max(_font(size).getlength(row['label']) for row in values) > column - s(12) and size > s(15):
            size -= s(1)
        date, note = _font(size), _font(s(19), 'Medium')
        notes = [self.wrap(row['text'], note, column - s(16), 3) if row['text'] else [] for row in values]
        deep = max(map(len, notes))

        def paint(draw, t):
            x, y = self.pad, self.pad
            self.headline(draw, font, rows, x, y, t)
            y += top
            rail, first = y + s(66), x + column // 2
            last = first + column * (len(values) - 1)
            draw.line((first, rail, last, rail), fill=self.look['rail'], width=s(4))
            run = min(1., t * 1.12)
            draw.line((first, rail, first + round((last - first) * run), rail), fill=self.look['accent'][0], width=s(4))
            for index, row in enumerate(values):
                shown = _ease((run - index / len(values)) * 3.2)
                center = first + column * index
                if shown <= 0:
                    continue
                radius = round(s(10) * shown)
                draw.ellipse((center - radius, rail - radius, center + radius, rail + radius), fill=self.look['accent'][0])
                self.text(draw, (center, rail - s(22)), row['label'], date, self.look['ink'], 'ms', shown)
                for line, words in enumerate(notes[index]):
                    self.text(draw, (center, rail + s(19) + line * s(25)), words, note, self.look['soft'], 'ma', shown)
        return (inner + 2 * self.pad, 2 * self.pad + top + s(80) + (s(12) + deep * s(25) if deep else 0)), paint


def _origin(item, width, height, size):
    from .montage_titles import plaque_origin
    position = item.get('position')
    if not position:
        portrait = size[1] > size[0]
        side = not portrait and item['kind'] in ('number', 'share')
        position = {'x': .94 if side else .5, 'y': .12 if portrait else .16}
    return plaque_origin({'position': position}, 0, 0, width, height, size)


@lru_cache(maxsize=10)
def _strip(description, size):
    from .montage_title_styles import unit
    scale = unit(size)
    painter = _Painter(json.loads(description), scale, size[0] - 2 * round(56 * scale))
    return tuple(painter.frame(index / (FRAMES - 1)) for index in range(FRAMES))


def strip(item, size):
    return _strip(json.dumps(content(item), ensure_ascii=False, sort_keys=True), tuple(size))


def preview(data):
    """One sheet with all frames for the browser."""
    from .montage_titles import _png
    size = data.get('width', 1280), data.get('height', 720)
    if size not in ((1280, 720), (1920, 1080), (1080, 1920)):
        raise DomainError('Недопустимый размер предпросмотра инфографики.')
    if data.get('kind') in MARKS:
        from .montage_marks import geometry
        return {'mark': geometry(data, size)}
    frames = strip(data, size)
    width, height = frames[0].size
    columns = max(1, min(FRAMES, round(math.sqrt(FRAMES * height / width))))
    sheet = Image.new('RGBA', (columns * width, -(-FRAMES // columns) * height))
    for index, image in enumerate(frames):
        sheet.paste(image, (index % columns * width, index // columns * height))
    x, y = _origin({'kind': data['kind']}, width, height, size)
    return {'sheet': _png(sheet), 'columns': columns, 'frames': FRAMES, 'width': width, 'height': height, 'x': x, 'y': y}


class GraphicOverlay:
    def __init__(self, rows, timeline, size, path=None):
        """path: asset id -> file of a picture, for collages."""
        from .montage_collage import CollagePainter
        from .montage_marks import MarkPainter
        self.items, self.size = resolve(rows, timeline), size       # marks may stand together with a panel
        self.panels = [row for row in self.items if row['kind'] not in (*MARKS, 'collage')]
        self.collages, self.collage = [row for row in self.items if row['kind'] == 'collage'], CollagePainter(size, path)
        self.marks = [row for row in self.items if row['kind'] in MARKS]
        self.starts = [row['start_ms'] for row in self.panels]
        self.cached, self.painter = (None, None, None), MarkPainter(size)

    def paint(self, frame, time_ms):
        whole = next((row for row in reversed(self.collages) if row['start_ms'] <= time_ms < row['end_ms']), None)
        if whole:
            if not isinstance(frame, Image.Image):
                from .gpu_pixels import cuda
                frame = Image.fromarray(cuda().asnumpy(frame))
            frame = self.collage.paint(frame, whole, time_ms)
        shown = [row for row in self.marks if row['start_ms'] <= time_ms < row['end_ms']]
        if shown:
            import numpy as np
            from .components import cpu_render
            from .gpu_pixels import cuda
            cp = np if cpu_render.get() else cuda()
            result = (np.array(frame) if cpu_render.get() else
                      frame.copy() if isinstance(frame, cp.ndarray) else cp.asarray(np.asarray(frame)))
            for row in shown:
                self.painter.paint(result, row, time_ms, cp)
            frame = Image.fromarray(result) if cpu_render.get() else result
        return self.panel(frame, time_ms)

    def panel(self, frame, time_ms):
        index = bisect_right(self.starts, time_ms) - 1
        if index < 0 or time_ms >= self.panels[index]['end_ms']:
            return frame
        row = self.panels[index]
        step, opacity, shift = pose(row, time_ms)
        if opacity <= 0:
            return frame
        import numpy as np
        from .components import cpu_render
        from .gpu_pixels import cuda
        from .montage_title_styles import unit
        from .montage_titles import _blend_plate
        cp = np if cpu_render.get() else cuda()
        if self.cached[:2] != (index, step):
            self.cached = index, step, cp.asarray(np.asarray(strip(row, self.size)[step]))
        art = self.cached[2]
        height, width = art.shape[:2]
        x, y = _origin(row, width, height, self.size)
        y += math.floor(shift * unit(self.size) + .5)
        result = (np.array(frame) if cpu_render.get() else
                  frame.copy() if isinstance(frame, cp.ndarray) else cp.asarray(np.asarray(frame)))
        _blend_plate(result, art, x, y, opacity, width, height, cp)
        return Image.fromarray(result) if cpu_render.get() else result


# --- suggestions ------------------------------------------------------------------------------------------------

_DIGITS = re.compile(r'(?<![\w.,])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|(?<![\w.,])\d+(?:[.,]\d+)?')
_SCALE = (('тыс', 1e3), ('thousand', 1e3), ('миллион', 1e6), ('млн', 1e6), ('million', 1e6),
          ('миллиард', 1e9), ('млрд', 1e9), ('billion', 1e9))
_PERCENT = re.compile(r'\s*(?:%|процент\w*|percent\b|per cent\b)', re.I)
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def numbers(text):
    """[(value, start, end)] for figures and Russian number words written in the text."""
    from .voice_numbers import FORMS, value
    found = []
    for match in _DIGITS.finditer(text):
        number = float(re.sub(r'[ \u00a0\u202f]', '', match.group()).replace(',', '.'))
        after = re.match(r'\s*([^\W\d_]+)', text[match.end():])
        scale = next((s for stem, s in _SCALE if after and after[1].casefold().startswith(stem)), None)
        found.append((number, match.start(), match.end()))
        if scale:
            found.append((number * scale, match.start(), match.end() + after.end()))
    run = []
    for match in [*_WORD.finditer(text), None]:
        known = match and match.group().casefold().replace('ё', 'е') in FORMS
        if run and (not known or text[run[-1].end():match.start()].strip()):
            parsed = value([word.group() for word in run])
            if parsed is not None and (len(run) > 1 or parsed > 2):
                found.append((float(parsed), run[0].start(), run[-1].end()))
            run = []
        # "3 миллиона" is already read together with its figure.
        if known and not (not run and re.search(r'\d\s*$', text[:match.start()])):
            run.append(match)
    return found


VERSION = 'infographics/1'
SYSTEM = """Ты помогаешь видеомонтажёру ставить инфографику в кадр. Даны фрагменты закадрового текста: text - сам фрагмент, before - то, что сказано перед ним.
Выбери только те фрагменты, где числа действительно важны зрителю и картинка поможет их понять. Лучше меньше, чем лишнее.
kind=compare: сравнение 2-5 величин одной природы и в одной единице (высота двух башен, население до и после). values: label и value.
kind=share: одна доля или процент от целого. values: одно value от 0 до 100, title - доля чего.
kind=timeline: 2-5 дат по порядку. values: label - год или век, как в тексте, text - что случилось, до 5 слов.
kind=number: одно впечатляющее число. values: одно value, unit - единица или что считаем ("метров", "человек"), title - о чём оно, до 6 слов.
Числа бери ТОЛЬКО из text и before, ничего не вычисляй, не округляй и не добавляй от себя. Подписи пиши словами из текста, на языке текста. Не бери номера глав, возраст мельком, время суток.
Для графики укажи id того фрагмента, где звучит последнее из её чисел.
Верни только JSON {"items":[{"id":1,"kind":"compare","title":"","unit":"","values":[{"label":"","value":0,"text":""}]}]}. Если подходящего нет, items пустой."""


class _Value(BaseModel):
    model_config = ConfigDict(extra='ignore')
    label: str = ''
    value: float = 0
    text: str = ''


class _Item(BaseModel):
    model_config = ConfigDict(extra='ignore')
    id: int
    kind: Literal['number', 'share', 'compare', 'timeline']
    title: str = ''
    unit: str = ''
    values: List[_Value] = Field(default_factory=list)


class _Batch(BaseModel):
    model_config = ConfigDict(extra='ignore')
    items: List[_Item]


def _told(words, source):
    """Every meaningful word of a caption has the same beginning as some word of the narration."""
    from .montage_title_ai import _covered
    return _covered([w for w in (m.casefold() for m in _WORD.findall(words)) if len(w) >= 4] or ['x'],
                    [w.casefold() for w in _WORD.findall(source)] + ['x'])


def ground(item, text, before):
    """Keep an answer only when its figures and words are in the narration. Returns content or None."""
    source = before + ' ' + text
    known = {round(number, 2) for number, _, _ in numbers(source)}
    values = []
    for row in item.values:
        if item.kind == 'timeline':
            if not row.label.strip() or row.label.strip().casefold() not in source.casefold():
                return None
            values.append({'label': row.label, 'text': row.text if _told(row.text, source) else ''})
        else:
            if round(row.value, 2) not in known:
                return None
            if item.kind == 'compare' and not _told(row.label, source):
                return None
            values.append({'label': row.label, 'value': row.value})
    try:
        result = content({'kind': item.kind, 'values': values, 'title': item.title if _told(item.title, source) else '',
                          'unit': item.unit if _told(item.unit, source) or len(item.unit) <= 3 else ''})
    except DomainError:
        return None
    if result['kind'] == 'compare' and len({row['value'] for row in result['values']}) < 2:
        return None
    if result['kind'] in ('number', 'share') and not (result['title'] or result['unit']):
        return None
    return result


def local(text):
    """Without AI only shares are certain: "42 процента населения" -> a ring with these words."""
    for number, _, end in numbers(text):
        percent = _PERCENT.match(text, end)
        if not percent or not 0 < number <= 100:
            continue
        rest = re.split(r'[.,;:!?—–()]', text[percent.end():], maxsplit=1)[0].split()
        if rest:
            return content({'kind': 'share', 'title': ' '.join(rest[:5])[:70], 'values': [{'value': number}]})
    return None


def _ask(service, rows):
    """{clip_id: [content]} from one cheap checked pass; None when the model is unavailable."""
    try:
        from .material_search import ai_stock
        key = ai_stock.api_key(service)
        if not key:
            return None
        payload = [{'id': index, 'text': row['quote'][:600], 'before': row['before'][-400:]}
                   for index, row in enumerate(rows, 1)][:160]
        digest = hashlib.sha256(json.dumps([VERSION, payload], ensure_ascii=False).encode()).hexdigest()
        path = ai_stock._cache_dir(service.root) / f'graphics-{digest}.json'
        try:
            parsed = _Batch.model_validate(json.loads(path.read_text('utf-8')))
        except (OSError, ValueError):
            sdk = ai_stock.make_sdk(key)
            try:
                parsed, _ = ai_stock.ask_json(sdk, SYSTEM, {'fragments': payload}, _Batch, max_tokens=8192)
            finally:
                sdk.close()
            try:
                path.write_text(parsed.model_dump_json(), 'utf-8')
            except OSError:
                pass
        result = {}
        for item in parsed.items:
            if 1 <= item.id <= len(payload):
                row = rows[item.id - 1]
                if found := ground(item, row['quote'], row['before']):
                    result.setdefault(row['clip_id'], []).append(found)
        return result
    except Exception as error:
        log.warning('Infographic suggestions unavailable: %s', type(error).__name__)
        return None


_LENGTH = {'number': 3800, 'share': 4200, 'compare': 5200, 'timeline': 5800}
_SOUND = {'number': 'count', 'share': 'count', 'compare': 'sweep', 'timeline': 'pop'}


def suggest(service, project_id):
    from .montage_dynamics import fragments
    from .montage_titles import resolve as resolve_titles
    edit = service.editing.get(project_id)
    doc, timeline = edit['document'], edit['timeline']
    rows = fragments(service, project_id, edit)
    told = []
    for index, row in enumerate(rows):
        row['before'] = ' '.join(other['quote'] for other in rows[max(0, index - 2):index])
        if numbers(row['quote']):
            told.append(row)
    answers = _ask(service, told) if told else {}
    busy = [(row['start_ms'], row['end_ms']) for row in resolve(doc.get('infographics', []), timeline)
            if not row.get('automatic')]
    busy += [(row['start_ms'], row['end_ms']) for row in resolve_titles(doc.get('titles', []), timeline)
             if row['kind'] in ('measurement', 'date', 'documentary')]
    suggestions, seen, last = [], set(), -math.inf
    for row in told:
        found = answers.get(row['clip_id'], []) if answers is not None else [x for x in (local(row['quote']),) if x]
        for item in found[:1]:
            at = 150
            if item['kind'] in ('number', 'share'):
                target = item['values'][0]['value']
                at = next((row['at'](start) for value, start, _ in numbers(row['quote'])
                           if round(value, 2) == round(target, 2)), 150)
            offset = max(0, min(round(at) - 200, round(row['length_ms']) - 900))
            start, length = row['start_ms'] + offset, _LENGTH[item['kind']]
            key = json.dumps([item['kind'], item['values']], ensure_ascii=False)
            if (key in seen or start - last < 14_000 or start + 2000 > timeline['duration_ms']
                    or any(begin < start + length and start < end for begin, end in busy)):
                continue
            seen.add(key)
            last = start
            title = item['title'][:1].upper() + item['title'][1:]
            suggestions.append({**item, 'title': title, 'id': uid(), 'clip_id': row['clip_id'], 'offset_ms': offset,
                                'duration_ms': length, 'sound': _SOUND[item['kind']], 'automatic': True})
    return {'revision': edit['revision'], 'suggestions': suggestions[:MAX_SUGGESTIONS], 'by_meaning': answers is not None}
