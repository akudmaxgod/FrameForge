"""Beats of the music, so that the cuts can fall on them. Counted on this computer, without AI."""
from collections import OrderedDict
import threading

import numpy as np

RATE, HOP, WINDOW = 11025, 128, 1024
FRAME_MS = 1000 * HOP / RATE
MIN_CLARITY = .12
_found, _lock = OrderedDict(), threading.Lock()


def _attacks(samples):
    """How much louder the bands of the sound became at every step."""
    level = float(np.sqrt(np.mean(samples ** 2))) if len(samples) >= WINDOW * 4 else 0
    if level < 1e-4:
        return np.zeros(0, dtype=np.float32)
    samples = samples * (.1 / level)
    edges = np.unique(np.geomspace(3, WINDOW // 2, 25).astype(int))
    window, count = np.hanning(WINDOW).astype(np.float32), (len(samples) - WINDOW) // HOP + 1
    bands = np.empty((count, len(edges) - 1), dtype=np.float32)
    for start in range(0, count, 2048):
        steps = np.arange(start, min(count, start + 2048))
        spectrum = np.abs(np.fft.rfft(samples[steps[:, None] * HOP + np.arange(WINDOW)] * window, axis=1))
        bands[steps] = np.add.reduceat(spectrum, edges[:-1], axis=1)
    rise = np.maximum(0, np.diff(np.log1p(bands), axis=0)).sum(axis=1)
    around = np.convolve(rise, np.ones(43) / 43, mode='same')
    rise = np.maximum(0, rise - around)
    if np.percentile(rise, 99) < 1:         # an even tone: only the noise of counting is left
        return np.zeros(0, dtype=np.float32)
    return rise / rise.std()


def beats_of(samples):
    """([beat time in ms], clarity 0..1); an empty list when the music has no steady pulse."""
    rise = _attacks(np.asarray(samples, dtype=np.float32))
    if len(rise) < 6000 / FRAME_MS:
        return [], 0.
    size = 2 ** int(np.ceil(np.log2(2 * len(rise))))
    match = np.fft.irfft(np.abs(np.fft.rfft(rise - rise.mean(), size)) ** 2)[:len(rise)]
    low, high = int(60_000 / 180 / FRAME_MS), int(60_000 / 60 / FRAME_MS) + 1
    lags = np.arange(low, high + 1)
    weight = np.exp(-.5 * (np.log2(lags * FRAME_MS / 500) / .9) ** 2)       # people feel a pulse near 120 a minute
    period = int(lags[np.argmax(match[low:high + 1] * weight)])
    clarity = float(match[period] / max(match[0], 1e-9))
    if clarity < MIN_CLARITY:
        return [], max(0., clarity)
    # The chain of beats with the strongest attacks and an even step (Ellis, 2007).
    kernel = np.exp(-.5 * (np.arange(-period, period + 1) * 32 / period) ** 2)
    local = np.convolve(rise, kernel, mode='same')
    steps = np.arange(-2 * period, -(period // 2) + 1)
    cost = -100 * np.log(-steps / period) ** 2
    score, back = local.copy(), np.full(len(local), -1)
    for n in range(len(local)):
        previous = n + steps
        usable = previous >= 0
        if usable.any():
            values = score[previous[usable]] + cost[usable]
            best = int(np.argmax(values))
            if values[best] > 0:
                score[n] += values[best]
                back[n] = previous[usable][best]
    n = len(score) - period + int(np.argmax(score[-period:]))
    chain = []
    while n >= 0:
        chain.append(n)
        n = back[n]
    chain = np.array(chain[::-1])
    strong = np.flatnonzero(local[chain] > .35 * np.median(local[chain]))      # silence before and after the music
    chain = chain[strong[0]:strong[-1] + 1] if len(strong) else chain[:0]
    # An attack is seen a little before it reaches the middle of the window; 21 ms is measured on known rhythms.
    return [round(float((n + 1) * FRAME_MS + 500 * WINDOW / RATE) + 21, 1) for n in chain], clarity


def beats(path):
    """{'beats': [ms in the file], 'tempo': per minute}; the file is decoded once per version."""
    import av
    stat = path.stat()
    key = str(path), stat.st_size, stat.st_mtime_ns
    with _lock:
        if key not in _found:
            parts = []
            with av.open(str(path)) as media:
                resampler = av.AudioResampler(format='flt', layout='mono', rate=RATE)
                for frame in media.decode(media.streams.audio[0]):
                    parts += [part.to_ndarray().ravel() for part in resampler.resample(frame)]
                parts += [part.to_ndarray().ravel() for part in resampler.resample(None)]
            found, _ = beats_of(np.concatenate(parts) if parts else [])
            _found[key] = {'beats': found, 'tempo': round(60_000 / float(np.median(np.diff(found)))) if len(found) > 2 else 0}
            if len(_found) > 8:
                _found.popitem(last=False)
        return _found[key]
