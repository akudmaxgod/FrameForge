"""Marks drawn over a frame: an arrow, a hand-made outline and a route with stops.

The geometry is computed here once; the browser strokes the same lines, so the montage and the finished video match.
"""
from functools import lru_cache
import json
import math

from PIL import Image, ImageDraw

from .domain import DomainError

KINDS = ('arrow', 'outline', 'route')
COLOURS = {'gold': '#FFC93C', 'red': '#FF4B3E', 'white': '#FFFFFF', 'blue': '#4FC3FF'}
SHADE = (8, 12, 20, 150)
MAX_STOPS = 8
SS = 2


def content(data):
    from .montage_titles import clean_text, plaque_position
    kind, points = data['kind'], data.get('points')
    if data.get('look', 'gold') not in COLOURS:
        raise DomainError('Выберите цвет отметки.')
    low, high = (2, MAX_STOPS) if kind == 'route' else (2, 2)
    if not isinstance(points, list) or not low <= len(points) <= high or None in points:
        raise DomainError('Отметьте на кадре точки: для маршрута от 2 до 8, для стрелки и обводки две.')
    result = []
    for point in points:
        place = plaque_position(point)
        if kind == 'route' and (label := clean_text(point.get('label', ''), 40)):
            place['label'] = label
        result.append(place)
    if all(abs(p['x'] - result[0]['x']) + abs(p['y'] - result[0]['y']) < .02 for p in result):
        raise DomainError('Точки отметки слишком близко друг к другу.')
    return {'kind': kind, 'look': data.get('look', 'gold'), 'title': '' if kind == 'route' else clean_text(data.get('title', ''), 40),
            'unit': '', 'values': [], 'points': result}


def _curve(points):
    """A smooth line through all stops (centripetal Catmull-Rom does not make loops)."""
    if len(points) == 2:
        return list(points)
    ends = [(2 * points[0][0] - points[1][0], 2 * points[0][1] - points[1][1]),
            (2 * points[-1][0] - points[-2][0], 2 * points[-1][1] - points[-2][1])]
    padded, line = [ends[0], *points, ends[1]], [points[0]]
    for a, b, c, d in zip(padded, padded[1:], padded[2:], padded[3:]):
        t0 = 0.
        t1 = t0 + max(1e-3, math.dist(a, b) ** .5)
        t2 = t1 + max(1e-3, math.dist(b, c) ** .5)
        t3 = t2 + max(1e-3, math.dist(c, d) ** .5)
        for n in range(1, 25):
            t = t1 + (t2 - t1) * n / 24
            mix = lambda p, q, u, v: tuple((v - t) / (v - u) * i + (t - u) / (v - u) * j for i, j in zip(p, q))
            low, middle, high = mix(a, b, t0, t1), mix(b, c, t1, t2), mix(c, d, t2, t3)
            line.append(mix(mix(low, middle, t0, t2), mix(middle, high, t1, t3), t1, t2))
    return line


def _shares(line):
    """Position of every point along the line, 0..1."""
    run = [0.]
    for a, b in zip(line, line[1:]):
        run.append(run[-1] + math.dist(a, b))
    return [value / max(run[-1], 1e-6) for value in run], run[-1]


@lru_cache(maxsize=64)
def _geometry(description, size):
    from .montage_captions import _font
    from .montage_title_styles import unit
    item, scale = json.loads(description), unit(size)
    places = [(p['x'] * size[0], p['y'] * size[1]) for p in item['points']]
    stroke, labels, stops = round(7 * scale, 2), [], []
    font_size = round((26 if item['kind'] == 'route' else 30) * scale)
    font = _font(font_size, 'Bold')

    def label(text, x, y, at):
        half = font.getlength(text) / 2 + stroke
        labels.append({'text': text, 'at': at, 'x': round(min(max(x, half), max(half, size[0] - half)), 2),
                       'y': round(min(max(y, font_size), size[1] - font_size * .6), 2)})

    if item['kind'] == 'arrow':
        (x0, y0), (x1, y1) = places
        bend = .16 if x1 >= x0 else -.16
        middle = (x0 + x1) / 2 + (y1 - y0) * bend, (y0 + y1) / 2 - (x1 - x0) * bend
        line = [tuple((1 - t) ** 2 * a + 2 * t * (1 - t) * m + t * t * b for a, m, b in zip(places[0], middle, places[1]))
                for t in (n / 32 for n in range(33))]
        if item['title']:
            above = y1 > y0
            label(item['title'], x0, y0 + (-1 if above else 1) * font_size * .95, 0)
    elif item['kind'] == 'outline':
        cx, cy = (places[0][0] + places[1][0]) / 2, (places[0][1] + places[1][1]) / 2
        rx, ry = max(stroke * 2, abs(places[1][0] - places[0][0]) / 2), max(stroke * 2, abs(places[1][1] - places[0][1]) / 2)
        line = []
        for n in range(73):         # a little more than a full turn with a drifting radius, as a pen does
            turn, drift = -2.2 + (2 * math.pi + .34) * n / 72, 1 + .045 * n / 72
            line.append((cx + rx * drift * math.cos(turn), cy + ry * drift * math.sin(turn)))
        if item['title']:
            below = cy + ry * 1.05 + font_size * 1.1
            label(item['title'], cx, below if below < size[1] - font_size * .6 else cy - ry * 1.05 - font_size, .75)
    else:
        line = _curve(places)
        shares, _ = _shares(line)
        for n, (x, y) in enumerate(places):
            at = shares[min(len(line) - 1, n * 24 if len(places) > 2 else n)]
            stops.append({'x': round(x, 2), 'y': round(y, 2), 'at': round(at, 4), 'r': round(9 * scale, 2)})
            if text := item['points'][n].get('label'):
                near = [places[k][1] for k in (n - 1, n + 1) if 0 <= k < len(places)]
                above = sum(near) / len(near) >= y          # on the side where the line does not go
                above = above and y > font_size * 2.4 or y > size[1] - font_size * 2.4
                label(text, x, y + font_size * (-1.05 if above else 1.15), round(at, 4))
    return {'line': [[round(x, 2), round(y, 2)] for x, y in line], 'stroke': stroke, 'colour': COLOURS[item['look']],
            'labels': labels, 'stops': stops, 'font': font_size, 'head': round(stroke * 4.2, 2) if item['kind'] == 'arrow' else 0,
            'dash': [round(stroke * 2.4, 2), round(stroke * 2.2, 2)] if item['kind'] == 'route' else None}


def geometry(item, size):
    return _geometry(json.dumps(content(item), ensure_ascii=False, sort_keys=True), tuple(size))


def reach(row, time_ms):
    """(drawn part of the line 0..1, opacity)."""
    length, entered, left = row['end_ms'] - row['start_ms'], time_ms - row['start_ms'], row['end_ms'] - time_ms
    draw = {'arrow': 450, 'outline': 650}.get(row['kind']) or max(900, min(4000, length * .6))
    t = max(0., min(1., entered / min(draw, length * .6)))
    return t * t * (3 - 2 * t), max(0., min(1., left / min(280, length / 4)))


def partial(line, share):
    """The first part of the line, by its length; at least two points."""
    if share >= 1:
        return line
    shares, _ = _shares(line)
    result = [line[0]]
    for n in range(1, len(line)):
        if shares[n] < share:
            result.append(line[n])
            continue
        t = (share - shares[n - 1]) / max(1e-9, shares[n] - shares[n - 1])
        result.append([a + (b - a) * t for a, b in zip(line[n - 1], line[n])])
        break
    return result


def _dashes(line, dash, gap):
    pieces, piece, room, drawing = [], [line[0]], dash, True
    for a, b in zip(line, line[1:]):
        length, done = math.dist(a, b), 0.
        while length - done > room:
            done += room
            point = [p + (q - p) * done / length for p, q in zip(a, b)]
            if drawing:
                pieces.append([*piece, point])
            piece, drawing = [point], not drawing
            room = dash if drawing else gap
        room -= length - done
        piece.append(b)
    if drawing and len(piece) > 1:
        pieces.append(piece)
    return pieces


def _tip(line, head):
    """(shortened line, triangle) of an arrow that has reached the end of the line."""
    tip, back = line[-1], next((p for p in reversed(line[:-1]) if math.dist(p, line[-1]) >= head * .8), line[0])
    length = max(1e-6, math.dist(back, tip))
    ux, uy = (tip[0] - back[0]) / length, (tip[1] - back[1]) / length
    base = [tip[0] - ux * head, tip[1] - uy * head]
    wing = head * .56
    body = [p for p in line if (tip[0] - p[0]) * ux + (tip[1] - p[1]) * uy > head * .8] or [line[0]]
    return [*body, base], [tip, [base[0] - uy * wing, base[1] + ux * wing], [base[0] + uy * wing, base[1] - ux * wing]]


def picture(item, size, share):
    """(RGBA picture, left, top): only the part of the frame which the mark takes."""
    from .montage_captions import _font
    art = geometry(item, size)
    line, stroke, font = partial(art['line'], share), art['stroke'], _font(art['font'] * SS, 'Bold')
    edge = stroke * 2 + max(art['head'], 0) + (art['stops'][0]['r'] if art['stops'] else 0)
    boxes = [(min(p[0] for p in art['line']) - edge, min(p[1] for p in art['line']) - edge,
              max(p[0] for p in art['line']) + edge, max(p[1] for p in art['line']) + edge)]
    for label in art['labels']:
        half = font.getlength(label['text']) / SS / 2 + stroke
        boxes.append((label['x'] - half, label['y'] - art['font'], label['x'] + half, label['y'] + art['font']))
    left, top = max(0, math.floor(min(b[0] for b in boxes))), max(0, math.floor(min(b[1] for b in boxes)))
    right, bottom = min(size[0], math.ceil(max(b[2] for b in boxes))), min(size[1], math.ceil(max(b[3] for b in boxes)))
    image = Image.new('RGBA', ((right - left) * SS, (bottom - top) * SS))
    at = lambda p: ((p[0] - left) * SS, (p[1] - top) * SS)
    body, triangle = _tip(line, art['head']) if art['head'] and len(line) > 2 else (line, None)
    pieces = _dashes(body, *art['dash']) if art['dash'] else [body]
    stops = [stop for stop in art['stops'] if stop['at'] <= share + 1e-6]
    if art['dash'] and share < 1:
        stops = [*stops, {'x': line[-1][0], 'y': line[-1][1], 'r': stroke * 1.1}]

    def layer(colour, extra):
        sheet = Image.new('RGBA', image.size)
        draw = ImageDraw.Draw(sheet)
        wide = max(1, round((stroke + 2 * extra) * SS))
        dot = lambda p, r: draw.ellipse((at(p)[0] - r * SS, at(p)[1] - r * SS, at(p)[0] + r * SS, at(p)[1] + r * SS), fill=colour)
        for piece in pieces:
            draw.line([at(p) for p in piece], fill=colour, width=wide, joint='curve')
            for end in (piece[0], piece[-1]):
                dot(end, stroke / 2 + extra)
        if triangle:
            draw.polygon([at(p) for p in triangle], fill=colour)
            if extra:
                draw.line([at(p) for p in (*triangle, triangle[0])], fill=colour, width=round(2 * extra * SS), joint='curve')
        for stop in stops:
            dot((stop['x'], stop['y']), stop['r'] + extra)
        return sheet
    image = Image.alpha_composite(layer(SHADE, stroke * .45), layer(art['colour'], 0))
    if share >= 1 or stops:
        draw = ImageDraw.Draw(image)
        for stop in stops:
            if 'at' in stop:
                r = stop['r'] * .45 * SS
                x, y = at((stop['x'], stop['y']))
                draw.ellipse((x - r, y - r, x + r, y + r), fill='#0B0F16')
    draw = ImageDraw.Draw(image)
    for label in art['labels']:
        if label['at'] <= share + 1e-6:
            draw.text(at((label['x'], label['y'] + art['font'] * .35)), label['text'], font=font, fill='#FFFFFF', anchor='ms',
                      stroke_width=round(art['font'] * .11 * SS), stroke_fill='#0B0F16')
    return image.resize((right - left, bottom - top), Image.Resampling.LANCZOS), left, top


class MarkPainter:
    """Keeps the finished picture of a mark: only the drawing itself is computed frame by frame."""

    def __init__(self, size):
        self.size, self.ready = size, {}

    def paint(self, result, row, time_ms, cp):
        import numpy as np
        from .montage_titles import _blend_plate
        share, opacity = reach(row, time_ms)
        if opacity <= 0:
            return
        if row['id'] not in self.ready or share < 1:
            image, x, y = picture(row, self.size, share)
            art = cp.asarray(np.asarray(image)), x, y
            if share >= 1:
                if len(self.ready) > 6:
                    self.ready.clear()
                self.ready[row['id']] = art
        else:
            art = self.ready[row['id']]
        height, width = art[0].shape[:2]
        _blend_plate(result, art[0], art[1], art[2], opacity, width, height, cp)
