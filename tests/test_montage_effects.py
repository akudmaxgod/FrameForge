import unittest

import numpy as np
from PIL import Image

from imagegen.domain import DomainError
from imagegen.finished_video_gpu import parity_error
from imagegen.gpu_pixels import cuda, effects
from imagegen.montage_effects import EFFECTS, apply_effects, cut_pulse, normalize_effects


def sample(width, height):
    y, x = np.indices((height, width))
    return Image.fromarray(np.stack(((x + 37) % 256, (y * 2) % 256, (2*x + y) % 256), -1).astype(np.uint8))


class EffectTests(unittest.TestCase):
    def test_legacy_migration_respects_explicit_values_and_rejects_invalid_settings(self):
        self.assertEqual(normalize_effects({'old_film': 75, 'light_leaks': 42}), {'film': 75, 'light': 42})
        self.assertEqual(normalize_effects({'old_film': 80, 'film': 0}), {'film': 0})
        for settings in ({'unknown': 5}, {'film': True}, {'vhs': 101}, {'crt': -1}, {'sepia': .5}, []):
            with self.subTest(settings=settings), self.assertRaises(DomainError):
                normalize_effects(settings)
        frame = sample(144, 96)
        self.assertEqual(apply_effects(frame, {'old_film': 60}, 78).tobytes(),
                         apply_effects(frame, {'film': 60}, 78).tobytes())

    def test_frame_corner_mask_and_cut_flash(self):
        frame = Image.new('RGB', (320, 180), (160, 135, 105))
        border = apply_effects(frame, {'film_frame': 100}, 0)
        self.assertEqual(border.getpixel((160, 90)), frame.getpixel((160, 90)))
        self.assertLess(border.getpixel((0, 0))[0], 12)
        self.assertEqual(cut_pulse(0, 0), 0)
        self.assertEqual(cut_pulse(1500, 1500), 1)
        center = (160, 90)
        dry = apply_effects(frame, {'light': 100}, 36)
        flash = apply_effects(frame, {'light': 100}, 36, cut=1)
        self.assertGreater(flash.getpixel(center)[0], dry.getpixel(center)[0])

    def test_each_effect_and_combination_match_cuda_without_leaving_the_device(self):
        cp = cuda()
        for size in ((320, 180), (180, 320)):
            frame = sample(*size)
            device = cp.asarray(np.asarray(frame))
            self.assertIs(effects(device, {}, 1), device)
            for settings in [{key: 100} for key in EFFECTS] + [dict.fromkeys(EFFECTS, 61)]:
                for index in (0, 39, 141):
                    with self.subTest(settings=settings, index=index, size=size):
                        self.assertIsInstance(effects(device, settings, index), cp.ndarray)
                        high, mean = parity_error(frame, settings, index, .35)
                        self.assertLessEqual(high, 1)
                        self.assertLess(mean, .01)

    def test_light_stays_in_frame_and_grows_with_the_slider(self):
        baseline = np.array([82, 75, 68], dtype=np.int16)
        frame = Image.new('RGB', (320, 180), tuple(baseline))
        for index in range(40, 55):
            samples = [np.asarray(apply_effects(frame, {'light': level}, index), dtype=np.int16)
                       for level in (30, 60, 100)]
            average_lift = [np.mean((pixels - baseline)[..., 0]) for pixels in samples]
            self.assertGreater(average_lift[0], 4)
            self.assertGreater(average_lift[1], average_lift[0] + 4)
            self.assertGreater(average_lift[2], average_lift[1] + 5)

    def test_film_grain_is_correlated_at_pixel_scale_and_vhs_has_a_permanent_head_band(self):
        frame = Image.new('RGB', (960, 540), (128, 128, 128))
        for index in (0, 24, 43, 86):
            rendered = np.asarray(apply_effects(frame, {'film': 100}, index), dtype=np.float32)
            grain = rendered[130:380, 220:700, 1]
            self.assertGreater(grain.std(), 9)
            self.assertLess(np.diff(grain, axis=1).std(), 1.12 * grain.std())
            video = np.asarray(apply_effects(frame, {'vhs': 100}, index), dtype=np.float32)
            self.assertGreater(video[-12:, :, 0].std(), 14)

    def test_common_stacks_preserve_the_center(self):
        frame = Image.new('RGB', (320, 180), (145, 121, 101))
        stacks = (('film', 'film_frame', 'soviet_film'), ('crt', 'vhs'), ('film', 'light'))
        for stack in stacks:
            for level in (60, 100):
                settings = dict.fromkeys(stack, level)
                pixels = np.asarray(apply_effects(frame, settings, 43))
                self.assertGreater(pixels[50:130, 90:230].mean(), 78)
                self.assertLessEqual(parity_error(frame, settings, 43)[0], 1)

    def test_noise_and_motion_are_deterministic_and_advance_with_the_frame(self):
        frame = sample(320, 180)
        for name in ('film', 'crt', 'vhs', 'light', 'soviet_film'):
            with self.subTest(name=name):
                first = apply_effects(frame, {name: 100}, 19).tobytes()
                self.assertEqual(first, apply_effects(frame, {name: 100}, 19).tobytes())
                self.assertNotEqual(first, apply_effects(frame, {name: 100}, 20).tobytes())
