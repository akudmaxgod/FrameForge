import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av
import numpy as np
from PIL import Image

from imagegen import export_fast
from imagegen.gpu_pixels import CudaImage, cuda, fit, image_from_video, video_frame
from imagegen.montage_media import StillReader


def noise(width, height, seed=3):
    return np.random.default_rng(seed).integers(0, 256, (height, width, 3), dtype=np.uint8)


class ConversionTests(unittest.TestCase):
    def test_rgb_to_yuv_is_identical_to_the_previous_conversion(self):
        extremes = np.where(np.random.default_rng(1).random((90, 160, 3)) > .5, 255, 0).astype(np.uint8)
        smooth = (np.indices((90, 160)).sum(axis=0)[:, :, None] * np.array([1, 2, 3]) % 256).astype(np.uint8)
        for array in (*(noise(160, 90, seed) for seed in range(6)), *(noise(1280, 720, seed) for seed in range(4)),
                      extremes, smooth):
            old = video_frame(Image.fromarray(array)).to_ndarray()
            new = export_fast.rgb_to_video_frame(Image.fromarray(array)).to_ndarray()
            self.assertTrue(np.array_equal(old, new))
            on_device = export_fast.rgb_to_video_frame(cuda().asarray(array)).to_ndarray()
            self.assertTrue(np.array_equal(old, on_device))

    def test_writer_frames_keep_their_pixels_when_the_download_buffer_is_reused(self):
        fast = export_fast.Fast()
        first = Image.fromarray(noise(160, 90, 31))
        second = Image.fromarray(noise(160, 90, 32))
        expected = video_frame(first).to_ndarray()
        queued = fast.frame(first, video_frame)
        fast.frame(second, video_frame)
        self.assertIsNotNone(fast._pinned_yuv)
        self.assertTrue(np.array_equal(queued.to_ndarray(), expected))

    def test_odd_sizes_are_rejected(self):
        with self.assertRaises(ValueError):
            export_fast.rgb_to_video_frame(Image.fromarray(noise(161, 90)))

    def make_video(self, path, hardware):
        with av.open(str(path), 'w') as out:
            stream = out.add_stream('h264_nvenc', rate=24)
            stream.width, stream.height, stream.pix_fmt = 320, 180, 'yuv420p'
            for index in range(6):
                frame = video_frame(Image.fromarray(noise(320, 180, index)))
                frame.pts = index
                for packet in stream.encode(frame):
                    out.mux(packet)
            for packet in stream.encode():
                out.mux(packet)

    def test_decoded_frames_convert_exactly_like_image_from_video(self):
        from av.codec.hwaccel import HWAccel
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'v.mp4'
            self.make_video(path, True)
            for hardware in (True, False):
                container = av.open(str(path), hwaccel=HWAccel('cuda', allow_software_fallback=False) if hardware else None)
                frames = list(container.decode(container.streams.video[0]))
                container.close()
                self.assertEqual(frames[0].format.name, 'nv12' if hardware else 'yuv420p')
                for frame in frames:
                    self.assertTrue(np.array_equal(np.asarray(image_from_video(frame)),
                                                   cuda().asnumpy(export_fast.decoded_to_device(frame))))


class GeometryTests(unittest.TestCase):
    def test_fit_on_the_device_matches_fit_for_every_framing(self):
        for source_size in ((200, 300), (320, 180), (90, 160), (160, 90)):
            image = Image.fromarray(noise(*source_size, seed=5))
            for fill in (True, False):
                old = np.asarray(fit(image, (160, 90), fill))
                new = cuda().asnumpy(export_fast.fit_device(cuda().asarray(np.asarray(image)), (160, 90), fill))
                self.assertTrue(np.array_equal(old, new), (source_size, fill))

    def test_rgb_crop_shares_channel_weights_without_changing_full_hd_pixels(self):
        image = Image.fromarray(noise(1920, 1080, seed=301))
        obj = CudaImage(image)
        self.assertIs(export_fast.resize_device(obj.data, image.size), obj.data)
        for size, box in [((1920, 1080), (137.4, 98.6, 1799.7, 1018.3)),
                          ((1080, 1920), (642.25, 3.5, 1251.1, 1064.2))]:
            expected = np.asarray(obj.resize(size, box))
            actual = cuda().asnumpy(export_fast.resize_device(obj.data, size, box))
            self.assertTrue(np.array_equal(expected, actual), (size, box))

    def test_still_reader_device_image_matches_for_static_and_moving_photos(self):
        plan = {'overscan': .06, 'scale_start': 1.0, 'scale_end': 1.12, 'pan_x_start': 0, 'pan_x_end': .05,
                'pan_y_start': 0, 'pan_y_end': -.03}
        with tempfile.TemporaryDirectory() as tmp:
            for width, height in ((320, 180), (200, 300)):
                path = Path(tmp) / f'{width}.png'
                Image.fromarray(noise(width, height, 9)).save(path)
                for clip in ({'camera_motion': plan, 'base_duration_ms': 4000}, {'base_duration_ms': 4000}):
                    reader = StillReader(path, clip)
                    for fill in (True, False):
                        for seconds in (0, 1.3, 3.9):
                            old = np.asarray(reader.image(seconds, (160, 90), fill))
                            new = cuda().asnumpy(export_fast.still_device(reader, seconds, (160, 90), fill))
                            self.assertTrue(np.array_equal(old, new), (width, height, bool(clip.get('camera_motion')), fill, seconds))
                    reader.close()


class WriterTests(unittest.TestCase):
    class Stream:
        def __init__(self, name, log, fail_at=None):
            self.name, self.log, self.fail_at = name, log, fail_at

        def encode(self, frame):
            if self.fail_at is not None and frame == self.fail_at:
                raise RuntimeError('encoder broke')
            self.log.append((self.name, frame))
            return [(self.name, frame)]

    def test_frames_are_muxed_in_the_order_they_were_queued(self):
        muxed, encoded = [], []
        out = SimpleNamespace(mux=muxed.append)
        video, audio = self.Stream('v', encoded), self.Stream('a', encoded)
        with export_fast.Sink(out, depth=2) as sink:
            for index in range(50):
                sink.put(video, index)
                sink.put(audio, index)
            sink.put(video, None)
        self.assertEqual(muxed, [item for index in range(50) for item in (('v', index), ('a', index))] + [('v', None)])

    def test_an_encoder_failure_reaches_the_producer_and_never_blocks_it(self):
        out = SimpleNamespace(mux=lambda packet: None)
        video = self.Stream('v', [], fail_at=3)
        with self.assertRaisesRegex(RuntimeError, 'encoder broke'):
            with export_fast.Sink(out, depth=1) as sink:
                for index in range(200):
                    sink.put(video, index)
        self.assertFalse(sink.thread.is_alive())

    def test_cancellation_stops_the_writer_before_the_container_closes(self):
        muxed = []
        out = SimpleNamespace(mux=muxed.append)
        video = self.Stream('v', [])
        with self.assertRaises(InterruptedError):
            with export_fast.Sink(out) as sink:
                sink.put(video, 1)
                raise InterruptedError('cancelled')
        self.assertFalse(sink.thread.is_alive())


class SwitchTests(unittest.TestCase):
    def test_unknown_readers_and_failures_fall_back_without_breaking_the_export(self):
        fast = export_fast.Fast()
        self.assertIsNone(fast.image(SimpleNamespace(), 0, (160, 90), False))
        self.assertTrue(fast.enabled)

        class Broken:
            def device_image(self, *args):
                raise RuntimeError('CUDA error')
        Broken.__name__ = 'VideoReader'
        self.assertIsNone(fast.image(Broken(), 0, (160, 90), False))
        self.assertFalse(fast.enabled)
        frame = fast.frame(Image.fromarray(noise(160, 90)), video_frame)
        self.assertTrue(np.array_equal(frame.to_ndarray(), video_frame(Image.fromarray(noise(160, 90))).to_ndarray()))

    def test_the_slow_flag_disables_the_fast_path(self):
        with patch.object(export_fast, 'ENABLED', False):
            self.assertFalse(export_fast.Fast().enabled)


class EndToEndTests(unittest.TestCase):
    """The same montage rendered with the previous per-frame path and with the fast path must decode to equal frames."""

    def setUp(self):
        from tests import test_montage_voice_fit as fixtures
        self.fixture = fixtures.IntegrationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.service, self.editor, self.pid = self.fixture.service, self.fixture.editor, self.fixture.pid

    def render_both(self, document, size=(160, 90)):
        from imagegen.export_worker import render
        results = []
        self.engaged = 0
        original = export_fast.Fast.image

        def counting(instance, *args):
            image = original(instance, *args)
            self.engaged += image is not None
            return image
        for fast in (False, True):
            out = self.service.root / ('fast.mp4' if fast else 'slow.mp4')
            with patch.object(export_fast, 'ENABLED', fast), patch.object(export_fast.Fast, 'image', counting):
                seconds = render(self.service, document, out, lambda *a: None, lambda: False, size=size)
            with av.open(str(out)) as media:
                video = [frame.to_ndarray() for frame in media.decode(video=0)]
            with av.open(str(out)) as media:
                audio = media.streams.audio[0].codec_context.name if media.streams.audio else None
            results.append((seconds, video, audio))
        return results

    def test_montage_with_a_transition_renders_the_same_frames_and_audio(self):
        job = self.editor.get(self.pid)
        doc = self.editor.validate(self.pid, job['document'])
        clips = doc['clips']
        if len(clips) > 1:
            doc['transitions'] = [{'left': clips[0]['edit_clip_id'], 'right': clips[1]['edit_clip_id'],
                                   'kind': 'white', 'duration_ms': 300}]
            doc = self.editor.validate(self.pid, doc)
        slow, fast = self.render_both(doc)
        self.assertGreater(self.engaged, 0, 'the fast image path was never used')
        self.assertEqual(slow[0], fast[0])
        self.assertEqual(slow[2], fast[2])
        self.assertEqual(len(slow[1]), len(fast[1]))
        self.assertGreater(len(fast[1]), 10)
        for index, (left, right) in enumerate(zip(slow[1], fast[1])):
            self.assertTrue(np.array_equal(left, right), f'frame {index} differs')

    def test_a_cancelled_export_stops_the_writer_and_raises(self):
        from imagegen.export_worker import render
        doc = self.editor.validate(self.pid, self.editor.get(self.pid)['document'])
        calls = {'n': 0}

        def cancelled():
            calls['n'] += 1
            return calls['n'] > 5
        before = threading.active_count()
        with self.assertRaises(InterruptedError):
            render(self.service, doc, self.service.root / 'cancel.mp4', lambda *a: None, cancelled, size=(160, 90))
        self.assertLessEqual(threading.active_count(), before)


if __name__ == '__main__':
    unittest.main()
