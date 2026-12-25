"""Prints what the export computes, so tests/montage_dynamics.test.mjs can compare the browser with it."""
import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image

from imagegen import montage_infographics as graphics
from imagegen import montage_motion as motion
from imagegen import montage_sounds as sounds

CLIP = {'edit_clip_id': 'a', 'start_ms': 1000, 'base_duration_ms': 9000, 'base_end_ms': 10000, 'media_type': 'image'}
timeline = {'clips': [CLIP], 'duration_ms': 10000}
accents = [{'id': kind, 'clip_id': 'a', 'offset_ms': 1500 * index, 'kind': kind, 'strength': 80, 'sound': 'hit'}
           for index, kind in enumerate(motion.ACCENTS)]
resolved = motion.resolve_accents(accents, timeline)
times = [1000 + 37 * step for step in range(230)]
row = {'start_ms': 1000, 'end_ms': 4800}
track = {'offset_ms': 500, 'trim_in_ms': 200, 'trim_out_ms': 7000, 'volume': 1}
spans = [[0, 900], [2100, 3000], [4200, 6000], [7200, 8000]]
ducker = sounds.Ducker(spans, track, 60)


def picture(a, b, c, size=(320, 180)):
    x, y = np.meshgrid(np.arange(size[0]), np.arange(size[1]))
    return Image.fromarray(np.stack(((x * a + y) % 256, (y * b + 40) % 256, (x + y * c) % 256), -1).astype(np.uint8))


first, second = picture(2, 1, 1), picture(1, 2, 3)
cases = [{'kind': kind, 'progress': progress, 'index': 41, 'zoom': 1, 'moveX': 0, 'moveY': 0, 'flash': 0}
         for kind in motion.JOINS.values() for progress in (.2, .5, .8)]
cases.append({'kind': 0, 'progress': 0, 'index': 0, 'zoom': 1.12, 'moveX': .01, 'moveY': -.012, 'flash': .25})
pixels = [base64.b64encode(np.asarray(motion.reference(
    first, second, case['kind'], case['index'], case['progress'], case['zoom'], case['moveX'], case['moveY'],
    case['flash'])).tobytes()).decode() for case in cases]
print(json.dumps({
    'timeline': timeline, 'accents': accents, 'times': times,
    'camera': [motion.camera(resolved, t) for t in times],
    'held': [motion.held_time(resolved, CLIP, t) for t in times],
    'graphic': row, 'pose': [graphics.pose(row, t) for t in times],
    'track': track, 'spans': spans, 'duck': [ducker.gain(t) for t in times],
    'joins': motion.JOINS, 'sounds': {name: value[0] for name, value in sounds.SOUNDS.items()},
    'cases': cases, 'pixels': pixels,
}))
