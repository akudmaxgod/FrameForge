"""Moving joins and camera accents of the montage: timing, the CUDA pass and its NumPy reference.

The browser draws the same shader (static/montage-motion-shader.mjs) and the same timing
(static/montage-motion.mjs); tests/montage_dynamics.test.mjs keeps both equal.
"""
from functools import lru_cache
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image

from .domain import DomainError

# Order matters: the number is the shader's `kind`.
JOINS = {'zoom': 1, 'whip': 2, 'slide': 3, 'burn': 4, 'glitch': 5, 'wipe': 6}
# Both pictures are on screen for the whole join, exactly as in a dissolve.
OVERLAPPING = frozenset(('dissolve', *JOINS))
TRANSITIONS = ('cut', 'dissolve', 'black', 'white', *JOINS)

RAMPS = ('slow_end', 'slow_start', 'slow_middle', 'fast_middle')     # the length of the clip stays the same
ACCENTS = {'punch': 900, 'pull': 900, 'shake': 460, 'flash': 360, 'freeze': 900}
MAX_ACCENTS = 400
FREEZE_HOLD = 450
_ID = re.compile(r'[A-Za-z0-9_-]{1,100}')


def _clamp(value):
    return max(0., min(1., value))


def _smooth(value):
    value = _clamp(value)
    return value * value * (3 - 2 * value)


def validate_accents(rows):
    from .montage_sounds import sound_name
    if not isinstance(rows, list) or len(rows) > MAX_ACCENTS:
        raise DomainError(f'Допускается до {MAX_ACCENTS} акцентов в одном монтаже.')
    result, used = [], set()
    for row in rows:
        if not isinstance(row, dict) or row.get('kind') not in ACCENTS:
            raise DomainError('Неизвестный акцент монтажа.')
        identity, clip_id = row.get('id'), row.get('clip_id')
        if (not isinstance(identity, str) or not _ID.fullmatch(identity) or identity in used
                or not isinstance(clip_id, str) or not _ID.fullmatch(clip_id)):
            raise DomainError('Некорректная привязка акцента.')
        used.add(identity)
        offset, strength = row.get('offset_ms'), row.get('strength', 70)
        if type(offset) not in (int, float) or not math.isfinite(offset) or not 0 <= offset <= 86_400_000:
            raise DomainError('Недопустимое время акцента.')
        if type(strength) is not int or not 1 <= strength <= 100:
            raise DomainError('Сила акцента должна быть от 1 до 100.')
        item = {'id': identity, 'clip_id': clip_id, 'offset_ms': round(offset, 3),
                'kind': row['kind'], 'strength': strength}
        if (sound := sound_name(row.get('sound'))) is not None:
            item['sound'] = sound
        if row.get('automatic'):
            item['automatic'] = True
        result.append(item)
    return result


def resolve_accents(rows, timeline):
    clips = {clip['edit_clip_id']: clip for clip in timeline['clips']}
    result = []
    for row in rows or ():
        clip = clips.get(row['clip_id'])
        if not clip:
            continue
        start = clip['start_ms'] + row['offset_ms']
        limit = clip.get('base_end_ms', clip['start_ms'] + clip['base_duration_ms'])
        if start < limit - 1000 / 24:
            result.append({**row, 'start_ms': start, 'end_ms': start + ACCENTS[row['kind']]})
    return sorted(result, key=lambda row: row['start_ms'])


def camera(accents, time_ms):
    """Extra zoom, shift (shares of the frame) and white flash of the whole picture at this moment."""
    zoom, move_x, move_y, flash = 1., 0., 0., 0.
    for row in accents:
        t = time_ms - row['start_ms']
        length = row['end_ms'] - row['start_ms']
        if not 0 <= t < length:
            continue
        kind, power, left = row['kind'], row['strength'] / 100, 1 - t / length
        if kind == 'punch':
            enter = _clamp(t / 130)
            zoom *= 1 + .16 * power * (1 - (1 - enter) ** 2) * (1 - _smooth((t - 480) / 420))
        elif kind == 'pull':
            zoom *= 1 + .16 * power * left * left
        elif kind == 'shake':
            reach = .016 * power * left * left
            zoom *= 1 + 2.2 * reach
            move_x += reach * math.sin(2 * math.pi * t / 97)
            move_y += .8 * reach * math.sin(2 * math.pi * t / 71 + 1.3)
        elif kind == 'flash':
            flash = max(flash, .8 * power * left * left)
        else:
            zoom *= 1 + .05 * power * _smooth(t / 90) * (1 - _smooth((t - 600) / 300))
            flash = max(flash, .45 * power * _clamp(1 - t / 200) ** 2)
    return zoom, move_x, move_y, flash


def ramped(clip, local_ms):
    """Clock of a clip whose speed changes on the way (from half to one and a half); both ends stay in place."""
    kind = clip.get('speed_ramp')
    span = (clip['trim_out_ms'] - clip['trim_in_ms']) / clip.get('playback_rate', 1)
    if not kind or not 0 < local_ms < span:
        return local_ms
    u = local_ms / span
    wave = .5 * math.sin(2 * math.pi * u) / (2 * math.pi)
    return span * {'slow_end': 1.5 * u - .5 * u * u, 'slow_start': .5 * u + .5 * u * u,
                   'slow_middle': u + wave, 'fast_middle': u - wave}[kind]


def held_time(accents, clip, time_ms):
    """Clip clock during a freeze accent: the picture stands still, then catches up at double speed."""
    if clip.get('science_atlas') or not (clip.get('media_type') == 'image' or clip.get('muted', True)):
        return time_ms
    for row in accents:
        t = time_ms - row['start_ms']
        if row['kind'] == 'freeze' and row['clip_id'] == clip['edit_clip_id'] and 0 <= t < 2 * FREEZE_HOLD:
            return time_ms - (t if t < FREEZE_HOLD else 2 * FREEZE_HOLD - t)
    return time_ms


def join(clip, time_ms):
    """(shader kind, progress) while the clip is arriving through a moving join, else None."""
    kind = JOINS.get(clip.get('in_kind'))
    local = time_ms - clip['start_ms']
    if not kind or not clip.get('in_ms') or local >= clip['in_ms']:
        return None
    return kind, _clamp(local / clip['in_ms'])


# --- pixels -----------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _kernel():
    from .finished_video_gpu import _CUDA_ADAPTER
    from .gpu_pixels import cuda
    source = (Path(__file__).with_name('static') / 'montage-motion-shader.mjs').read_text(encoding='utf-8-sig')
    body = source.split('`', 2)[1]
    body = re.sub(r'^((?:float|V3|int|uint) \w+\()', r'inline __device__ \1', body, flags=re.M)
    body = re.sub(r'(?<![\w.])(?:[0-9]+\.[0-9]*|\.[0-9]+)(?![\w.])', r'\g<0>f', body)
    body = body.replace('floor(', 'floorf(')
    adapter = (_CUDA_ADAPTER.replace('const unsigned char* src,', 'const unsigned char* srcA, const unsigned char* srcB,', 1)
               .replace('#define PASS src,', '#define PASS srcA, srcB,').split('inline __device__ V3 readPixel')[0]) + r"""
inline __device__ V3 readLayer(SOURCE int layer, int x, int y, int width, int height) {
    const unsigned char* p = (layer ? srcB : srcA) + 3 * (min(height-1, max(0, y)) * width + min(width-1, max(0, x)));
    return rgb(p[0] / 255.f, p[1] / 255.f, p[2] / 255.f);
}
"""
    entry = r"""
extern "C" __global__ void montage_motion(
    const unsigned char* srcA, const unsigned char* srcB, unsigned char* dst, int width, int height, int kind, int frame,
    float progress, float zoom, float moveX, float moveY, float flash) {
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || y >= height) return;
    Motion m = {progress, zoom, moveX, moveY, flash, kind, frame, width, height};
    float3 color = motionPixel(srcA, srcB, x, y, m);
    unsigned char* out = dst + 3 * (y * width + x);
    out[0] = (unsigned char)floorf(sat(color.x) * 255.f + .5f);
    out[1] = (unsigned char)floorf(sat(color.y) * 255.f + .5f);
    out[2] = (unsigned char)floorf(sat(color.z) * 255.f + .5f);
}
"""
    return cuda().RawKernel(adapter + body + entry, 'montage_motion', options=('--fmad=false',))


def apply_motion(first, second=None, *, kind=0, progress=0., zoom=1., move_x=0., move_y=0., flash=0., index=0):
    """Join two frames and/or move the camera. Accepts PIL frames or device arrays, like gpu_pixels.blend."""
    from .components import cpu_render
    second = first if second is None else second
    values = progress, zoom, move_x, move_y, flash
    if cpu_render.get():
        return reference(first, second, kind, index, *values)
    from .gpu_pixels import cuda
    cp = cuda()
    a, b = (cp.ascontiguousarray(frame if isinstance(frame, cp.ndarray) else
                                 cp.asarray(np.asarray(frame.convert('RGB')))) for frame in (first, second))
    if a.shape != b.shape:
        raise ValueError('Кадры перехода имеют разный размер.')
    height, width = a.shape[:2]
    result = cp.empty_like(a)
    _kernel()(((width + 31) // 32, (height + 7) // 8), (32, 8),
              (a, b, result, *map(np.int32, (width, height, kind, index)), *map(np.float32, values)))
    return result


def _ramp(a, b, value):
    t = np.clip((value - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _cloud(x, y, seed):
    from .montage_effects import _noise
    col, row = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
    u, v = _ramp(0, 1, x - col), _ramp(0, 1, y - row)
    a, b = _noise(col, row, seed), _noise(col, row + 1, seed)
    a = a + (_noise(col + 1, row, seed) - a) * u
    b = b + (_noise(col + 1, row + 1, seed) - b) * u
    return a + (b - a) * v


def reference(first, second, kind, index, progress, zoom, move_x, move_y, flash):
    """NumPy version of the shader for CPU installations and parity tests."""
    from .montage_effects import _noise
    layers = [np.asarray(frame.convert('RGB') if isinstance(frame, Image.Image) else frame, dtype=np.float32) / 255
              for frame in (first, second)]
    height, width = layers[0].shape[:2]
    p, w = float(progress), float(width)
    cx, cy = width * .5 - .5, height * .5 - .5
    x = (cx + (np.arange(width, dtype=np.float32) - cx) / zoom + move_x * width)[None, :]
    y = (cy + (np.arange(height, dtype=np.float32) - cy) / zoom + move_y * height)[:, None]

    def pick(layer, col, row):
        pixels = layers[layer]
        px, py = np.clip(col, 0, width - 1), np.clip(row, 0, height - 1)
        left, top = px.astype(np.int32), py.astype(np.int32)
        u, v = (px - left)[..., None], (py - top)[..., None]
        right, bottom = np.minimum(left + 1, width - 1), np.minimum(top + 1, height - 1)
        above = pixels[top, left] + (pixels[top, right] - pixels[top, left]) * u
        below = pixels[bottom, left] + (pixels[bottom, right] - pixels[bottom, left]) * u
        return above + (below - above) * v

    still = zoom == 1 and not move_x and not move_y

    def closer(layer, share, dx=0., dy=0.):
        """The central part of a picture enlarged to the frame; Pillow's bilinear is the same sampling, much faster."""
        w2, h2 = width * share / 2, height * share / 2
        box = width / 2 + dx - w2, height / 2 + dy - h2, width / 2 + dx + w2, height / 2 + dy + h2
        image = Image.fromarray(np.rint(layers[layer] * 255).astype(np.uint8))
        return np.asarray(image.resize((width, height), Image.Resampling.BILINEAR, box=box), dtype=np.float32) / 255

    burst = 1 - abs(2 * p - 1)
    u, v = x / width, y / height
    if kind == 1:
        q, amount = 1 - p, float(_ramp(.38, .62, p))
        scales = 1 / (1 + 1.5 * p * p), 1 / (1 + .55 * q * q)
        color = 0
        for layer, share in ((0, 1 - amount), (1, amount)):
            for i in range(10 if share else 0):
                s = (1 - .17 * burst * i / 9) * scales[layer]
                color = color + (closer(layer, s) if still else pick(layer, cx + (x - cx) * s, cy + (y - cy) * s)) * share
        color = color * (.1 * (1 + .16 * burst))
    elif kind == 2:
        travel, blur = float(_ramp(0, 1, p)) * w, .88 * p * (1 - p) * w
        color = 0
        if still:
            # Only columns move, so the whole blur is one matrix per picture.
            weights = np.zeros((2, width, width), dtype=np.float32)
            columns = np.arange(width)
            for i in range(32):
                at = x[0] + travel + (i / 31 - .5) * blur
                layer = (at >= w - .5).astype(np.int32)
                at = np.clip(at - layer * w, 0, width - 1)
                left = at.astype(np.int32)
                np.add.at(weights, (layer, columns, left), 1 - (at - left))
                np.add.at(weights, (layer, columns, np.minimum(left + 1, width - 1)), at - left)
            for layer in (0, 1):
                color = color + np.matmul(weights[layer] / 32, layers[layer])
        else:
            for i in range(32):
                at = x + travel + (i / 31 - .5) * blur
                color = color + np.where((at < w - .5)[..., None], pick(0, at, y), pick(1, at - w, y))
            color = color / 32
    elif kind == 3:
        shown = 1 - (1 - p) ** 3
        edge = (1 - shown) * w
        shadow = .38 * (1 - _ramp(0, .07 * w, edge - x))
        color = np.where((x >= edge)[..., None], pick(1, x - edge, y),
                         pick(0, x + .28 * shown * w, y) * ((1 - .5 * shown) * (1 - shadow))[..., None])
    elif kind == 4:
        color = pick(0, x, y)
        color = color + (pick(1, x, y) - color) * float(_ramp(.30, .70, p))
        burst = float(_ramp(0, .45, p) * (1 - _ramp(.55, 1, p)))
        heat = (.66 * _cloud(2.9 * u + 1.9 * p + 3, 2.1 * v - .7 * p + 5, 31)
                + .34 * _cloud(6.7 * u - 1.3 * p + 9, 5.1 * v + .8 * p + 4, 57))
        glow = np.clip((heat - (1.02 - .74 * burst)) * 2.1, 0, 1) * float(_ramp(0, .12, burst))
        light = np.stack((np.ones_like(glow), .38 + .46 * glow, .07 + .50 * glow * glow), -1)
        color = color + (1 - color) * light * np.maximum(.94 * glow, .22 * burst)[..., None]
    elif kind == 5:
        band = ((y + .5) * 18 / height).astype(np.int32)
        seed = index // 2
        shift = np.where(_noise(band, 3, seed) > .45, (_noise(band, 5, seed) - .5) * .26 * burst * w, 0)
        at, split = x + shift, .013 * burst * w

        def channels(layer):
            return np.stack((pick(layer, at + split, y)[..., 0], pick(layer, at, y)[..., 1],
                             pick(layer, at - split, y)[..., 2]), -1)
        color = np.where((_noise(band, 9, seed) < p)[..., None], channels(1), channels(0))
        color = color + (((_noise(x.astype(np.int32), y.astype(np.int32), index) - .5) * .14 * burst)[..., None])
    elif kind == 6:
        front = (.62 * u + .38 * v + (_cloud(5 * u, 4 * v, 11) - .5) * .30 + (_cloud(17 * u, 13 * v, 12) - .5) * .08)
        edge = 1.5 * float(_ramp(0, 1, p)) - .25
        amount = (1 - _ramp(edge - .035, edge + .035, front))[..., None]
        color = pick(0, x, y)
        color = color + (pick(1, x, y) - color) * amount
        color = color + np.array([1, .92, .78], dtype=np.float32) * (.9 * amount * (1 - amount))
    elif still:
        color = layers[0]
    elif max(abs(move_x), abs(move_y)) <= (1 - 1 / zoom) / 2:
        color = closer(0, 1 / zoom, move_x * width, move_y * height)
    else:
        color = pick(0, x, y)
    color = color + (1 - color) * flash
    return Image.fromarray(np.floor(np.clip(color, 0, 1) * 255 + .5).astype(np.uint8))
