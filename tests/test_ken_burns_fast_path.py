import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from imagegen import ken_burns
from imagegen.server import local_animation_request


def gpu_available():
    try:
        from imagegen.gpu_pixels import cuda
        cuda()
        return True
    except Exception:
        return False


def sample_image(size=(640, 360)):
    rng = np.random.default_rng(7)
    small = rng.integers(0, 255, (size[1] // 8, size[0] // 8, 3), dtype=np.uint8)
    return Image.fromarray(small).resize(size, Image.Resampling.BICUBIC)


@unittest.skipUnless(gpu_available(), 'нужна CUDA-видеокарта')
class FusedYuvTests(unittest.TestCase):
    def test_fused_kernel_matches_rgb_then_convert_path(self):
        from imagegen.gpu_pixels import CudaImage, video_frame
        image = sample_image()
        source = CudaImage(image)
        for box in ((0.0, 0.0, 640.0, 360.0), (13.5, 7.25, 600.75, 338.5)):
            fast = source.resize_yuv420((320, 180), box)
            reference = video_frame(source.resize((320, 180), box)).to_ndarray()
            self.assertEqual(reference.shape, fast.shape)
            diff = np.abs(fast.astype(int) - reference.astype(int))
            self.assertLessEqual(int(diff.max()), 1)
            self.assertLess(float((diff > 0).mean()), 0.01)

    def test_odd_size_is_rejected(self):
        from imagegen.gpu_pixels import CudaImage
        with self.assertRaises(ValueError):
            CudaImage(sample_image()).resize_yuv420((321, 180))

    def test_clip_renders_with_expected_frame_count(self):
        import av
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'clip.mp4'
            try:
                info = ken_burns.render_ken_burns_video(sample_image((1280, 720)).tobytes() and _png(sample_image((1280, 720))),
                                                        out, 'slow_zoom_in', 1.0, 24, (1280, 720))
            except Exception as error:  # NVENC may be missing on a build machine
                self.skipTest(f'NVENC недоступен: {error}')
            self.assertEqual(24, info['frames'])
            with av.open(str(out)) as container:
                self.assertEqual(24, sum(1 for _ in container.decode(video=0)))


def _png(image):
    import io
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


class PrefetchTests(unittest.TestCase):
    def test_items_arrive_in_order(self):
        self.assertEqual(list(range(50)), list(ken_burns._prefetch(iter(range(50)), depth=2)))

    def test_producer_error_reaches_consumer(self):
        def broken():
            yield 1
            raise RuntimeError('boom')
        with self.assertRaises(RuntimeError):
            list(ken_burns._prefetch(broken()))

    def test_early_stop_does_not_hang(self):
        generator = ken_burns._prefetch(iter(range(10_000)), depth=2)
        self.assertEqual(0, next(generator))
        generator.close()


class FakeService:
    def __init__(self, scenes):
        self.scenes = scenes

    def scene(self, scene_id):
        return self.scenes[scene_id]


def scene(engine, project='p1'):
    return {'project_id': project, 'data': {'animation': {'selected_engine': engine}}}


class LocalAnimationRequestTests(unittest.TestCase):
    path = '/api/projects/p1/animation/generate'

    def setUp(self):
        self.service = FakeService({'a': scene('ken_burns'), 'b': scene('ken_burns'), 'v': scene('veo_lite'),
                                    'x': scene('ken_burns', project='p2')})

    def test_only_local_scenes_skip_the_global_lock(self):
        self.assertTrue(local_animation_request(self.service, self.path, {'scene_ids': ['a', 'b']}))
        self.assertFalse(local_animation_request(self.service, self.path, {'scene_ids': ['a', 'v']}))
        self.assertFalse(local_animation_request(self.service, self.path, {'scene_ids': ['x']}))
        rebuild = '/api/projects/p1/animation/regenerate-local'
        self.assertTrue(local_animation_request(self.service, rebuild, {'scene_ids': ['a']}))
        self.assertFalse(local_animation_request(self.service, rebuild, {'scene_ids': ['v']}))

    def test_whole_project_unknown_scene_and_other_paths_keep_the_lock(self):
        self.assertFalse(local_animation_request(self.service, self.path, {}))
        self.assertFalse(local_animation_request(self.service, self.path, {'scene_ids': []}))
        self.assertFalse(local_animation_request(self.service, self.path, {'scene_ids': ['missing']}))
        self.assertFalse(local_animation_request(self.service, '/api/projects/p1/animation/select', {'scene_ids': ['a']}))
        self.assertFalse(local_animation_request(self.service, self.path, {'scene_ids': [1]}))


if __name__ == '__main__':
    unittest.main()
