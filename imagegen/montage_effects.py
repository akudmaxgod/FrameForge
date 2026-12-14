"""Montage effect settings and the NumPy reference for the shared WebGL/CUDA shader."""
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from .domain import DomainError

EFFECTS = ('film', 'film_frame', 'crt', 'vhs', 'light', 'sepia', 'monochrome', 'soviet_film')
LEGACY_EFFECTS = {'old_film': 'film', 'light_leaks': 'light'}


def normalize_effects(settings):
    if (not isinstance(settings, dict) or set(settings) - (set(EFFECTS) | LEGACY_EFFECTS.keys())
            or any(type(value) is not int or not 0 <= value <= 100 for value in settings.values())):
        raise DomainError('Интенсивность визуального эффекта должна быть от 0 до 100.')
    result = {new: settings[old] for old, new in LEGACY_EFFECTS.items() if old in settings}
    result.update((key, settings[key]) for key in EFFECTS if key in settings)
    return result


def strengths(settings):
    return tuple(settings.get(key, settings.get(legacy, 0)) / 100
                 for key, legacy in zip(EFFECTS, ('old_film', '', '', '', 'light_leaks', '', '', '')))


def cut_pulse(time_ms, *cuts):
    """A brief flash arriving inbound, then fading across the edit."""
    return max((max(0., 1. - abs(time_ms - cut) / 165.) ** 2 for cut in cuts if cut > 0),
               default=0.)


@lru_cache(maxsize=1)
def shader_body():
    path = Path(__file__).with_name('static') / 'montage-effect-shader.mjs'
    return path.read_text(encoding='utf-8-sig').split('`', 2)[1]


def _hash(x, y, frame):
    with np.errstate(over='ignore'):
        n = (np.asarray(x, dtype=np.uint32) * np.uint32(374761393)
             + np.asarray(y, dtype=np.uint32) * np.uint32(668265263)
             + np.asarray(frame, dtype=np.uint32) * np.uint32(2246822519))
        n = (n ^ (n >> np.uint32(13))) * np.uint32(1274126177)
    return n ^ (n >> np.uint32(16))


def _noise(x, y, frame):
    return (_hash(x, y, frame) & np.uint32(65535)).astype(np.float32) / 65535


def _ramp(a, b, value):
    t = np.clip((value - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _wave(frame, period):
    remainder = np.asarray(frame % period, dtype=np.float32)
    return _ramp(0, 1, 1 - abs(2 * remainder / period - 1))


def _window(dx, dy, edge, radius, feather):
    x = np.maximum(0, np.abs(dx) - (1 - edge - radius))
    y = np.maximum(0, np.abs(dy) - (1 - edge - radius))
    return _ramp(radius - feather, radius + feather, np.sqrt(x*x + y*y))


def _luma(color):
    return (color[..., 0] * .299 + color[..., 1] * .587 + color[..., 2] * .114)[..., None]


def _rgb(red, green, blue):
    return np.array([red, green, blue], dtype=np.float32)


def _mix(color, target, amount):
    return color + (target - color) * amount


def _pixel_shift(value):
    return np.floor(value + .5001).astype(np.int32)


def _screen_coord(coord):
    return (coord * 2048 + .5002).astype(np.int32) - 1024


def _screen_shift(coordinate, radial, amplitude):
    offset = (abs(coordinate) * radial // 1024) * amplitude
    return np.sign(coordinate) * ((offset + 32768) // 65536)


def _grain(x, y, frame, scale):
    step = max(1, int(2 * scale + .5))
    inverse = np.float32(1 / step)
    gx = (x + frame % 3).astype(np.float32) * inverse
    gy = (y + (frame // 3) % 3).astype(np.float32) * inverse
    col, row = gx.astype(np.int32), gy.astype(np.int32)
    u, v = gx - col.astype(np.float32), gy - row.astype(np.float32)
    a, b = _noise(col, row, frame), _noise(col, row + 1, frame)
    a += (_noise(col + 1, row, frame) - a) * u
    b += (_noise(col + 1, row + 1, frame) - b) * u
    return a + (b - a) * v - .5


def _debris(x, y, frame, scale):
    tile = max(14, int(44 * scale + .5))
    inverse = np.float32(1 / tile)
    gx, gy = x.astype(np.float32) * inverse, y.astype(np.float32) * inverse
    col, row = gx.astype(np.int32), gy.astype(np.int32)
    stamp = _hash(col, row, (frame + col % 2) // 2 + 159)

    def field(shift, mask):
        return ((stamp >> np.uint32(shift)) & np.uint32(mask)).astype(np.float32)

    density = field(0, 255)
    cx, cy = .25 + field(8, 63) / 126, .27 + field(14, 63) / 137
    dx, dy = gx - col.astype(np.float32) - cx, gy - row.astype(np.float32) - cy
    size = field(20, 31) / 31
    lean = (field(26, 31) / 31 - .5) * 1.8
    hair = dx - lean * dy - 1.5 * dy * dy
    strand = (1 - _ramp(.008, .027, abs(hair))) * (1 - _ramp(.14, .25, abs(dy)))
    radius = .025 + .080 * size
    oval = dx*dx + (dy * (1.2 + size)) ** 2
    dust = 1 - _ramp(.16, 1, oval / (radius * radius))
    polarity = np.where((stamp & np.uint32(2147483648)) != 0, np.float32(-.48), np.float32(.37))
    return np.where(density < 211, np.float32(0), np.where(density > 250, strand, dust)) * polarity


def apply_effects(frame, settings, index, cut=0.):
    """Render the montage effect stack on an RGB PIL frame for reference/CPU callers."""
    film, frame_border, crt, vhs, light, sepia, mono, soviet = strengths(settings)
    if not any((film, frame_border, crt, vhs, light, sepia, mono, soviet)):
        return frame
    pixels = np.asarray(frame.convert('RGB'), dtype=np.float32) / 255
    height, width = pixels.shape[:2]
    y, x = np.ogrid[:height, :width]
    u = (x.astype(np.float32) + .5) / width
    v = (y.astype(np.float32) + .5) / height
    dx, dy = 2*u - 1, 2*v - 1
    edge = dx*dx + dy*dy
    scale = max(.25, min(width / 1280, height / 720))
    sx, sy = x, y

    def read(col, row):
        return pixels[np.clip(row, 0, height - 1), np.clip(col, 0, width - 1)]

    if film:
        sx = sx + _pixel_shift((_noise(3, 2, index) - .5) * film * 8 * scale)
        sy = sy + _pixel_shift((_noise(4, 9, index) - .5) * film * 6 * scale)
    if crt:
        cx, cy = _screen_coord(u), _screen_coord(v)
        radial = (cx * cx + cy * cy + 512) // 1024
        level = _pixel_shift(100 * crt)
        sx = sx + _screen_shift(cx, radial, (width * 1664 * level + 50000) // 100000)
        sy = sy + _screen_shift(cy, radial, (height * 1664 * level + 50000) // 100000)
        crt_shift = _screen_shift(cx, radial, _pixel_shift(352 * crt * scale))
        dropout = _ramp(.92, .994, _noise(8, 14, index)) * (1 - _ramp(.004, .028, abs(v - _noise(27, 5, index))))
        sx = sx + _pixel_shift((_noise(y, 2, index) - .42) * dropout * 42 * crt * scale)
    if vhs:
        sweep = np.float32(.06) + np.float32(.88) * np.float32(index % 108) / 107
        tracking = 1 - _ramp(.010, .044, abs(v - sweep))
        head = _ramp(.91, .955, v)
        line_noise = _noise(y, 7, index) - .5
        sway = _wave(index + y // 3, 61) - .5
        sx = sx + _pixel_shift((sway * 8 + line_noise * (5 + 53*tracking + 46*head) + head * 8) * vhs * scale)

    color = read(sx, sy)
    signal = _luma(color)
    if crt:
        color[..., 0] = read(sx + crt_shift, sy)[..., 0]
        color[..., 2] = read(sx - crt_shift, sy)[..., 2]
    if vhs:
        step = max(2, _pixel_shift(2 * scale))
        inverse = np.float32(1 / step)
        grid = np.floor(sx.astype(np.float32) * inverse + .0001).astype(np.int32) * step
        a, b = _luma(read(grid - step, sy)), _luma(read(grid + 2 * step, sy))
        soft = a + (b - a) * ((sx - grid + step).astype(np.float32) * (inverse / 3))[..., None]
        y_signal = .46 * signal + .54 * soft
        spread = max(2, _pixel_shift(9 * scale))
        left, right = read(sx - spread, sy), read(sx + spread, sy)
        smear = ((left - _luma(left)) * .65 + (right - _luma(right)) * .35) * 1.33
        color = _mix(color, y_signal * 1.05 + .027 + smear, vhs)
    if film:
        flicker = .99 + .12 * (_noise(16, 1, index) - .5) + .042 * (_wave(index, 15) - .5)
        luma = _luma(color)[..., 0]
        aged = _mix(color, luma[..., None], .30) * _rgb(.870, .805, .715) * flicker + _rgb(.084, .079, .074)
        grain = _grain(x, y, index, scale) * (.18 + .20 * np.clip(4 * luma * (1 - luma), 0, 1))
        run = index // 13
        position = .09 + .82 * _noise(33, 4, run)
        position += np.float32(index % 13 - 6) * np.float32(.00019)
        scratch = ((1 - _ramp(.00045, .0016, abs(u - position + .0006 * dy))) *
                   _ramp(.01, .15, v) * (1 - _ramp(.71, .995, v)) * (.12 + .11 * _noise(3, y // 18, run)))
        color = _mix(color, aged + (grain + _debris(x, y, index, scale) + scratch)[..., None], film)
    soviet_shade = 0.
    if soviet:
        luma = _luma(color)
        stock = _mix(color, luma, .53) * _rgb(.83, .84, .74)
        tint = _mix(_rgb(.046, .064, .069), _rgb(.112, .104, .057), luma)
        texture = (_noise(x, y, index + 19)[..., None] - .5) * .036
        vignette = .22 * _ramp(.40, 1.95, edge)
        color = _mix(color, (stock + tint + texture) * (1 - vignette[..., None]), soviet)
        soviet_shade = (vignette * soviet)[..., None]
    if sepia:
        color = _mix(color, _luma(color) * _rgb(1.14, .91, .65) + _rgb(.032, .018, .012), sepia)
    if mono:
        color = _mix(color, _luma(color), mono)

    if crt or light:
        radius = max(1, _pixel_shift(11 * scale))
        neighbors = (_luma(read(sx-radius, sy)) + _luma(read(sx+radius, sy))
                     + _luma(read(sx, sy-radius)) + _luma(read(sx, sy+radius))) * .25
        halo = _ramp(.39, .83, neighbors * .78 + signal * .22)
        if crt:
            color = color + (1 - color) * _rgb(.73, 1, .82) * (.21 * halo * crt)
        if light:
            travel, swell = _wave(index + 19, 139), _wave(index + 43, 187)
            left = 1 - _ramp(.01, 1, ((u - (.02 + .26*travel)) * (2 + .64*swell))**2 +
                             ((v - (.21 + .53*swell)) * (1.25 + .64*travel))**2)
            right = 1 - _ramp(.02, 1, ((u - (.97 - .18*swell)) * (2.62 - .72*travel))**2 +
                              ((v - (.79 - .58*travel)) * (1.68 + .38*swell))**2)
            leaks = (_rgb(1, .42 + .24*travel, .13) * (left[..., None]**2 * (.47 + .21*swell)) +
                     _rgb(1, .28 + .28*swell, .26) * (right[..., None]**2 * .44))
            flash = _rgb(1, .76, .48) * np.minimum(.76, halo * .42 + .58 * cut)
            glow = leaks + (1 - leaks) * flash
            color = color + (1 - color) * glow * light
    if vhs:
        snow = _noise(x // 3, y, index + 37) - .5
        stripe = _noise(5, y, index + 81) - .5
        interference = (snow * (.061 + tracking*.20 + head*.24) +
                        (stripe*.19 + .044) * (tracking + head) + tracking*.046)
        color = color + (interference * vhs)[..., None]

    shade = .33 * _ramp(.28, 1.87, edge) * film
    if crt:
        period = max(3, _pixel_shift(4 * scale))
        cycle = y.astype(np.float32) * np.float32(1 / period)
        line = np.maximum(0, cycle - np.floor(cycle + .0001))
        scan = .255 - .225 * _ramp(0, 1, 1 - abs(2 * line - 1))
        snow = (_noise(x, y, index + 41) - .5) * (.083 + dropout * .44)
        color = color * (1 - crt * scan * (1 - .23 * vhs))[..., None] + (snow * crt)[..., None]
        bezel = _window(dx, dy, .038, .185, .028)
        shade = np.maximum(shade, crt * np.maximum(.20 * _ramp(.34, 1.86, edge), .98 * bezel))
    if frame_border:
        corners = _window(dx, dy, .015, .216, .031)
        side = np.maximum(abs(dx), abs(dy))
        irregularity = .014 * (1 - (2 * (u + v) - 2) ** 2)
        vignette = .43 * _ramp(.26, 1.86, edge) + .34 * _ramp(.69, 1.016, side + irregularity)
        shade = np.maximum(shade, frame_border * np.maximum(vignette, .994 * corners))
    color *= 1 - np.maximum(0, shade[..., None] - soviet_shade) / (1 - soviet_shade)
    return Image.fromarray(np.floor(np.clip(color, 0, 1) * 255 + .5).astype(np.uint8))
