"""Beats of the music, a changing speed, collages and marks in a finished file."""
import unittest

import numpy as np

from imagegen import montage_beats, montage_collage, montage_infographics as graphics, montage_motion as motion
from imagegen.domain import DomainError
from tests import test_montage_dynamics as dynamics


def rhythm(per_minute, seconds, noise=.02):
    random, rate = np.random.default_rng(1), montage_beats.RATE
    sound = random.normal(0, noise, int(seconds * rate)) + .15 * np.sin(2 * np.pi * 220 * np.arange(int(seconds * rate)) / rate)
    length = int(.12 * rate)
    hit = np.sin(2 * np.pi * 70 * np.arange(length) / rate) * np.exp(-np.arange(length) / rate * 30)
    times = np.arange(.3, seconds - .3, 60 / per_minute)
    for at in times:
        sound[int(at * rate):int(at * rate) + length] += hit
    return sound, times * 1000


class BeatTests(unittest.TestCase):
    def test_beats_are_found_in_time(self):
        for per_minute in (75, 90, 120, 128):
            sound, wanted = rhythm(per_minute, 40)
            found, clarity = montage_beats.beats_of(sound)
            self.assertGreater(clarity, .3)
            self.assertGreaterEqual(len(found), len(wanted) - 2)
            self.assertLess(max(min(abs(wanted - time)) for time in found), 21, per_minute)

    def test_no_rhythm_is_not_invented(self):
        random, clock = np.random.default_rng(2), np.arange(40 * montage_beats.RATE) / montage_beats.RATE
        for sound in (np.zeros(40 * montage_beats.RATE), random.normal(0, .1, len(clock)), np.sin(2 * np.pi * 220 * clock), np.zeros(10)):
            self.assertEqual(montage_beats.beats_of(sound)[0], [])

    def test_a_file_is_read(self):
        import tempfile
        import wave
        from pathlib import Path
        sound, wanted = rhythm(100, 20)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'music.wav'
            with wave.open(str(path), 'wb') as out:
                out.setparams((1, 2, montage_beats.RATE, 0, 'NONE', ''))
                out.writeframes((np.clip(sound, -1, 1) * 32000).astype('<i2').tobytes())
            found = montage_beats.beats(path)
        self.assertAlmostEqual(found['tempo'], 100, delta=2)
        self.assertLess(max(min(abs(wanted - time)) for time in found['beats']), 21)


class ContentTests(unittest.TestCase):
    ROW = {'id': 'c', 'kind': 'collage', 'images': [{'asset_id': 'a0', 'label': ' Город '}, {'asset_id': 'a1'}], 'start_ms': 0, 'duration_ms': 2000}

    def test_collage(self):
        [row] = graphics.validate_graphics([self.ROW])
        self.assertEqual((row['look'], row['images']), ('dark', [{'asset_id': 'a0', 'label': 'Город'}, {'asset_id': 'a1'}]))
        for images in (None, [{'asset_id': 'a0'}], [{'asset_id': 'a0'}] * 5, [{'asset_id': '../x'}] * 2, ['a0', 'a1']):
            with self.assertRaises(DomainError):
                graphics.validate_graphics([{**self.ROW, 'images': images}])
        for size in ((1920, 1080), (1080, 1920)):
            for count in (2, 3, 4):
                for left, top, w, h in montage_collage.cells(count, *size):
                    self.assertTrue(left > 0 and top > 0 and left + w < size[0] and top + h < size[1])

    def test_speed_keeps_both_ends(self):
        clip = {'trim_in_ms': 100, 'trim_out_ms': 4100}
        for kind in motion.RAMPS:
            times = [motion.ramped({**clip, 'speed_ramp': kind}, t) for t in range(0, 5000, 20)]
            self.assertTrue(all(a < b for a, b in zip(times, times[1:])), kind)
            self.assertAlmostEqual(motion.ramped({**clip, 'speed_ramp': kind}, 3999.999), 4000, delta=.01)
            self.assertEqual(motion.ramped({**clip, 'speed_ramp': kind}, 4500), 4500)
        self.assertEqual(motion.ramped(clip, 777), 777)


class FileTests(unittest.TestCase):
    def test_collage_and_mark_are_in_the_file(self):
        base = dynamics.ExportTests('test_joins_accents_infographics_and_sounds_are_in_the_file')
        base.setUp()
        self.addCleanup(base.doCleanups)
        first = base.doc['clips'][0]['edit_clip_id']
        base.doc['transitions'] = []
        base.doc['infographics'] = [
            {'id': 'c', 'kind': 'collage', 'look': 'light', 'images': [{'asset_id': 'a1'}, {'asset_id': 'a2'}], 'clip_id': first,
             'offset_ms': 0, 'duration_ms': 1900},
            {'id': 'm', 'kind': 'outline', 'look': 'white', 'points': [{'x': .3, 'y': .2}, {'x': .7, 'y': .8}], 'start_ms': 2500, 'duration_ms': 3000}]
        for cpu in (True, False):
            with self.subTest(cpu=cpu):
                frames, _ = base.export(cpu)
                blue, green = frames[30][90, 80], frames[30][90, 240]
                self.assertGreater(blue[2], blue[0] + 90)
                self.assertGreater(green[1], green[0] + 60)
                ring = frames[100][90]                              # the middle row crosses the outline on both sides
                bright = np.flatnonzero(ring.min(axis=1) > 190)
                self.assertTrue(len(bright) and bright.min() < 110 and bright.max() > 210, bright)
        base.doc['infographics'][0]['images'][0]['asset_id'] = 'foreign'
        with self.assertRaises(DomainError):
            base.service.editing.validate(base.pid, base.doc)


if __name__ == '__main__':
    unittest.main()
