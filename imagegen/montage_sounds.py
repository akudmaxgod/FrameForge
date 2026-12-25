"""Built-in montage sounds, synthesised here, and the music level under narration.

Nothing is downloaded or licensed: every sound is computed from noise and sines with a fixed seed,
so the preview and the export play identical samples.
"""
from base64 import b64encode
from bisect import bisect_right
from collections import OrderedDict
from functools import lru_cache
from io import BytesIO
import math
import threading
import wave

import numpy as np

from .domain import DomainError

RATE = 48000
# name: label, length, moment of the main accent (it lands on the join or on the word)
SOUNDS = {
    'whoosh': ('Вжух', 640, 300),
    'sweep': ('Быстрый вжух', 380, 170),
    'hit': ('Удар', 950, 12),
    'pop': ('Щелчок', 150, 8),
    'shutter': ('Затвор камеры', 280, 14),
    'glitch': ('Цифровой сбой', 340, 60),
    'burn': ('Шорох плёнки', 720, 330),
    'rise': ('Нарастание', 1500, 1440),
    'count': ('Бег счётчика', 900, 0),
}
MAX_DUCK = 90
ATTACK, RELEASE, MERGE = 220, 480, 760


def sound_name(value):
    if value in (None, '', 'none'):
        return None
    if not isinstance(value, str) or value not in SOUNDS:
        raise DomainError('Неизвестный звук монтажа.')
    return value


def validate_design(value):
    if not isinstance(value, dict):
        raise DomainError('Недопустимые настройки звуков монтажа.')
    volume = value.get('volume', .45)
    if type(volume) not in (int, float) or not math.isfinite(volume) or not 0 <= volume <= 1:
        raise DomainError('Недопустимая громкость звуков монтажа.')
    result = {'enabled': bool(value.get('enabled')), 'volume': round(volume, 3)}
    if value.get('transitions') is False:    # joins are silent, accents and infographics keep their sounds
        result['transitions'] = False
    return result


def validate_ducking(value):
    if type(value) is not int or not 0 <= value <= MAX_DUCK:
        raise DomainError(f'Приглушение музыки должно быть от 0 до {MAX_DUCK} %.')
    return value


# --- synthesis --------------------------------------------------------------------------------------------------

def _bands(noise, centers, width):
    """Noise split into log-spaced bands (one row per centre frequency)."""
    spectrum = np.fft.rfft(noise)
    frequency = np.maximum(np.fft.rfftfreq(len(noise), 1 / RATE), 1)
    return np.stack([np.fft.irfft(spectrum * np.exp(-.5 * (np.log2(frequency / c) / width) ** 2), len(noise))
                     for c in centers])


def _air(rng, seconds, low, high, peak, spread, *, back=True):
    """A pass of moving air: the brighter the band, the closer to the peak it sounds."""
    count = round(seconds * RATE)
    t = np.arange(count) / RATE
    centers = np.geomspace(low, high, 11)
    rows = _bands(rng.standard_normal(count), centers, .42)
    rows /= np.sqrt(np.mean(rows ** 2, axis=1, keepdims=True)) + 1e-9
    result = np.zeros(count)
    for index, row in enumerate(rows):
        height = index / (len(rows) - 1)
        rise = spread * (1.25 - .85 * height)
        fall = rise * (.8 if back else .18)
        envelope = np.exp(-.5 * ((t - peak) / np.where(t < peak, rise, fall)) ** 2)
        result += row * envelope * (1 - .55 * height)
    return result


def _place(mono, start=-.5, stop=.5):
    """Move the sound across the stereo field at constant power."""
    angle = (np.linspace(start, stop, len(mono)) + 1) * math.pi / 4
    return np.stack((mono * np.cos(angle), mono * np.sin(angle)))


def _click(rng, count, at, frequency, decay, amount=1.):
    t = np.arange(count) / RATE - at
    body = np.where(t >= 0, np.exp(-np.maximum(t, 0) / decay), 0)
    return amount * body * (np.sin(2 * math.pi * frequency * t) + .7 * rng.standard_normal(count))


@lru_cache(maxsize=len(SOUNDS))
def samples(name):
    """Stereo float32 at 48 kHz, peak 0.9 with silent edges."""
    label, length, peak = SOUNDS[name]
    rng = np.random.default_rng(sum(map(ord, name)))
    seconds, count = length / 1000, round(length * RATE / 1000)
    t = np.arange(count) / RATE
    if name == 'whoosh':
        result = _place(_air(rng, seconds, 140, 5200, peak / 1000, .105), -.7, .7)
    elif name == 'sweep':
        result = _place(_air(rng, seconds, 320, 8200, peak / 1000, .058), .6, -.6)
    elif name == 'hit':
        pitch = 46 + 88 * np.exp(-t / .035)
        body = np.sin(2 * math.pi * np.cumsum(pitch) / RATE) * np.exp(-t / .24)
        knock = _bands(rng.standard_normal(count), [420], .9)[0]
        knock *= np.exp(-t / .03) / (np.abs(knock).max() + 1e-9)
        room = np.stack([_bands(rng.standard_normal(count), [230], .9)[0] for _ in range(2)])
        room *= np.exp(-t / .22) / (np.abs(room).max() + 1e-9)
        result = body + .55 * knock + .16 * room
    elif name == 'pop':
        result = _place(np.sin(2 * math.pi * np.cumsum(520 + 900 * np.exp(-t / .012)) / RATE) * np.exp(-t / .022), 0, 0)
    elif name == 'shutter':
        first = _click(rng, count, .006, 2600, .006) + .6 * _click(rng, count, .011, 900, .012)
        second = _click(rng, count, .098, 1900, .009, .8) + .5 * _click(rng, count, .104, 620, .018)
        result = _place(first + second, -.1, .1)
    elif name == 'glitch':
        step = round(.021 * RATE)
        result = np.zeros((2, count))
        for index, begin in enumerate(range(0, count, step)):
            if rng.random() < .72:
                piece = t[begin:begin + step]
                tone = np.sign(np.sin(2 * math.pi * rng.uniform(180, 2600) * piece)) * .5
                hiss = np.repeat(rng.uniform(-1, 1, step // 9 + 1), 9)[:len(piece)]
                result[:, begin:begin + step] = (tone + hiss) * np.array([[rng.uniform(.3, 1)], [rng.uniform(.3, 1)]])
        result *= np.exp(-t / .19)
    elif name == 'burn':
        air = _air(rng, seconds, 260, 3600, peak / 1000, .135)
        crackle = (rng.random(count) > .9985) * rng.uniform(-1, 1, count)
        crackle = np.convolve(crackle, np.exp(-np.arange(240) / 38), 'full')[:count]
        result = _place(air / np.abs(air).max() + .5 * crackle * np.sin(math.pi * t / seconds), -.4, .4)
    elif name == 'rise':
        air = _air(rng, seconds, 180, 7600, peak / 1000, .52, back=False)
        tone = np.sin(2 * math.pi * np.cumsum(110 * 2 ** (2 * t / seconds)) / RATE) * (t / seconds) ** 2
        result = _place(air / np.abs(air).max() + .22 * tone * (t < peak / 1000), -.2, .2)
    else:
        mono = np.zeros(count)
        clock = 0.
        while clock < seconds - .05:
            mono += _click(rng, count, clock + .002, 1750, .0035, .55 + .45 * clock / seconds)
            clock += .036 + .075 * (clock / seconds) ** 2
        result = _place(mono, -.15, .15)
    fade_in, fade_out = min(96, count), min(round(.03 * RATE), count)
    result[:, :fade_in] *= np.linspace(0, 1, fade_in)
    result[:, count - fade_out:] *= np.linspace(1, 0, fade_out)
    result = (result * (.9 / np.abs(result).max())).astype(np.float32)
    result.setflags(write=False)
    return result


@lru_cache(maxsize=1)
def catalogue():
    """Everything the browser needs to preview the sounds."""
    result = {}
    for name, (label, length, peak) in SOUNDS.items():
        buffer = BytesIO()
        with wave.open(buffer, 'wb') as output:
            output.setnchannels(2)
            output.setsampwidth(2)
            output.setframerate(RATE)
            output.writeframes(np.rint(samples(name).T * 32767).astype('<i2').tobytes())
        result[name] = {'label': label, 'duration_ms': length, 'peak_ms': peak,
                        'wav': b64encode(buffer.getvalue()).decode('ascii')}
    return result


# --- what sounds when -------------------------------------------------------------------------------------------

def events(document, timeline, accents, graphics=()):
    """Sound cues in timeline milliseconds, sorted. Works on resolved accents and infographics."""
    design = document.get('sound_design') or {}
    if not design.get('enabled') or not design.get('volume', .45):
        return []
    volume = design.get('volume', .45)
    joins = {(row['left'], row['right']): row for row in document.get('transitions', ())}
    result = []

    def add(name, at_ms, power):
        if name:
            result.append({'sound': name, 'start_ms': at_ms - SOUNDS[name][2], 'gain': volume * power})
    for left, right in zip(timeline['clips'], timeline['clips'][1:]):
        row = joins.get((left['edit_clip_id'], right['edit_clip_id']))
        if row and right['in_ms'] and design.get('transitions', True):
            middle = right['in_ms'] / 2 if right['in_kind'] not in ('black', 'white') else 0
            add(row.get('sound'), right['start_ms'] + middle, 1)
    for row in accents:
        add(row.get('sound'), row['start_ms'], .5 + row['strength'] / 200)
    for row in graphics:
        add(row.get('sound'), row['start_ms'], .8)
    return sorted(result, key=lambda row: row['start_ms'])


class SoundMixer:
    """Adds the cues to consecutive blocks of the exported sound."""

    def __init__(self, cues):
        self.pending = [(round(row['start_ms'] * RATE / 1000), samples(row['sound']), row['gain']) for row in cues]
        self.position = 0
        self.active = []

    def add(self, block, start):
        stop = start + block.shape[1]
        while self.position < len(self.pending) and self.pending[self.position][0] < stop:
            self.active.append(self.pending[self.position])
            self.position += 1
        keep = []
        for begin, sound, gain in self.active:
            lo, hi = max(start, begin), min(stop, begin + sound.shape[1])
            if hi > lo:
                block[:, lo - start:hi - start] += sound[:, lo - begin:hi - begin] * gain
            if begin + sound.shape[1] > stop:
                keep.append((begin, sound, gain))
        self.active = keep


# --- music under the voice --------------------------------------------------------------------------------------

def speech_spans(levels, step_ms=20):
    """Spoken parts of a loudness curve; short pauses inside a phrase stay part of it."""
    levels = np.asarray(levels, dtype=np.float32)
    if not len(levels) or levels.max() < 10 ** (-52 / 20):
        return []
    threshold = max(10 ** (-50 / 20), float(np.percentile(levels, 95)) * .07)
    loud = np.flatnonzero(levels > threshold)
    spans = []
    for index in loud:
        begin, end = int(index) * step_ms, (int(index) + 1) * step_ms
        if spans and begin - spans[-1][1] <= MERGE:
            spans[-1][1] = end
        else:
            spans.append([begin, end])
    return [span for span in spans if span[1] - span[0] >= 100]


_spans, _spans_lock = OrderedDict(), threading.Lock()


def voice_spans(path):
    """Speech intervals of an audio file in file milliseconds; the file is decoded once per version."""
    import av
    stat = path.stat()
    key = str(path), stat.st_size, stat.st_mtime_ns
    with _spans_lock:
        if key in _spans:
            _spans.move_to_end(key)
            return _spans[key]
        rate, block, tail, levels = 16000, 320, np.zeros(0, dtype=np.float32), []
        with av.open(str(path)) as media:
            resampler = av.AudioResampler(format='flt', layout='mono', rate=rate)

            def measure(frames):
                nonlocal tail
                for frame in frames:
                    tail = np.concatenate((tail, frame.to_ndarray().ravel()))
                    whole = len(tail) // block * block
                    if whole:
                        levels.append(np.sqrt(np.mean(tail[:whole].reshape(-1, block) ** 2, axis=1)))
                        tail = tail[whole:]
            for frame in media.decode(media.streams.audio[0]):
                measure(resampler.resample(frame))
            measure(resampler.resample(None))
        spans = speech_spans(np.concatenate(levels) if levels else [], 1000 * block / rate)
        _spans[key] = spans
        while len(_spans) > 8:
            _spans.popitem(last=False)
        return spans


class Ducker:
    """Music level under narration: down shortly before a phrase, back up after it."""

    def __init__(self, spans, track, percent):
        offset = track.get('offset_ms', 0) - track['trim_in_ms']
        self.spans = [(max(begin, track['trim_in_ms']) + offset, min(end, track['trim_out_ms']) + offset)
                      for begin, end in spans if end > track['trim_in_ms'] and begin < track['trim_out_ms']]
        self.starts = [span[0] for span in self.spans]
        self.depth = percent / 100 * min(1, track.get('volume', 1) * 4)

    def gain(self, time_ms):
        index = bisect_right(self.starts, time_ms)
        level = 0.
        if index:
            level = max(level, 1 - max(0, time_ms - self.spans[index - 1][1]) / RELEASE)
        if index < len(self.spans):
            level = max(level, 1 - (self.starts[index] - time_ms) / ATTACK)
        return 1 - self.depth * max(0., min(1., level))
