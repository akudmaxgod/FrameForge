from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from PIL import Image

from imagegen.domain import DomainError
from imagegen.service import Service, _resized_reference_pixel_hash, reference_pixel_hash


def frame(color):
    output = BytesIO()
    Image.new('RGB', (1024, 576), color).save(output, format='PNG')
    return output.getvalue()


class FlowReferencePixelsTests(unittest.TestCase):
    def test_repeated_upload_reuses_exact_pixel_check_and_respects_file_changes(self):
        class AfterDuplicateCheck(Exception):
            pass

        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'ref.png'
            Image.new('RGB', (40, 40), 'red').save(path)
            ref = {'purpose': 'location', 'name': 'Room', 'sha256': 'different', 'path': 'ref.png'}
            service = SimpleNamespace(
                root=root,
                db=SimpleNamespace(one=lambda *_: None, all=lambda *_: [ref]),
                scene=lambda _: {'project_id': 'p', 'current_revision': 1},
                project=lambda _: {'visual_format': 'standard'},
            )
            service._process_image_bytes = lambda data, size: Service._process_image_bytes(service, data, size)

            def stop_after_duplicates(*args, **kwargs):
                raise AfterDuplicateCheck()

            service.scene_snapshot = stop_after_duplicates
            for _ in range(2):
                with self.assertRaisesRegex(DomainError, 'Room'):
                    Service.upload_scene_image(service, 'scene', frame('red'))
            warm = _resized_reference_pixel_hash.cache_info()
            previous = reference_pixel_hash(path)
            self.assertEqual(_resized_reference_pixel_hash.cache_info().hits, warm.hits + 1)
            with self.assertRaises(AfterDuplicateCheck):
                Service.upload_scene_image(service, 'scene', frame('blue'))

            Image.new('RGB', (43, 40), 'blue').save(path)
            self.assertNotEqual(reference_pixel_hash(path), previous)
            with self.assertRaisesRegex(DomainError, 'Room'):
                Service.upload_scene_image(service, 'scene', frame('blue'))
