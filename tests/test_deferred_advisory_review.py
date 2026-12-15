"""Frame uploads from Flow must not wait for the slow advisory reviews.

Required checks (size, matte, text) still run before a frame is accepted; the people/hand
detectors and identity similarity run after the frame is saved and annotate its snapshot."""
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from imagegen.service import Service
from imagegen.worker import Worker
from tests.helpers import project_with_rendered_scene, png



# These tests cover the optional people/hand counter, which is off by default.
from unittest import mock as _people_mock
_people_counts = _people_mock.patch('imagegen.worker.PEOPLE_COUNT_CHECKS', True)
def setUpModule(): _people_counts.start()
def tearDownModule(): _people_counts.stop()

class DeferredAdvisoryReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix='ff_deferred_review_')
        self.addCleanup(shutil.rmtree, self.temp_dir, True)
        self.service = Service(Path(self.temp_dir))
        self.worker = Worker(self.service)
        self.pid, self.ids, _ = project_with_rendered_scene(self.service, 2)

    def _new_image(self, shade):
        from PIL import Image
        import io
        buffer = io.BytesIO()
        Image.new('RGB', (1280, 720), (shade, 40, 90)).save(buffer, format='PNG')
        return buffer.getvalue()

    def _upload(self, scene_id, shade, *, defer=True):
        validator = lambda snapshot, pixels: self.worker.validate_external_scene_image(
            snapshot, pixels, defer_advisory=defer)
        return self.service.upload_scene_image(scene_id, self._new_image(shade), image_validator=validator)

    def _snapshot(self, generation_id):
        row = self.service.db.one('SELECT snapshot FROM generations WHERE id=?', (generation_id,))
        return json.loads(row['snapshot'])

    def _fake_reviews(self):
        def geometry(snapshot, image):
            snapshot['composition_review'] = {'status': 'not_flagged', 'method': 'yolo_geometry'}
        def identity(snapshot, image):
            snapshot['identity_review'] = {'status': 'not_applicable', 'method': 'reference_face_similarity'}
        return (patch.object(self.worker, '_review_scene_geometry', side_effect=geometry),
                patch.object(self.worker, '_review_scene_identity', side_effect=identity))

    def test_upload_does_not_run_detectors_and_marks_review_pending(self):
        geometry, identity = self._fake_reviews()
        with geometry as geo, identity as ident:
            result = self._upload(self.ids[0], 120)
        self.assertEqual(geo.call_count, 0)
        self.assertEqual(ident.call_count, 0)
        snapshot = self._snapshot(result['generation_id'])
        self.assertTrue(snapshot['advisory_review_pending'])
        self.assertEqual(snapshot['composition_review']['status'], 'pending')
        self.assertEqual(snapshot['identity_review']['status'], 'pending')

    def test_background_review_fills_results_and_clears_pending(self):
        geometry, identity = self._fake_reviews()
        with geometry as geo, identity as ident:
            result = self._upload(self.ids[0], 121)
            self.worker.run_advisory_review(result['generation_id'])
        self.assertEqual((geo.call_count, ident.call_count), (1, 1))
        snapshot = self._snapshot(result['generation_id'])
        self.assertNotIn('advisory_review_pending', snapshot)
        self.assertEqual(snapshot['composition_review']['status'], 'not_flagged')
        self.assertEqual(snapshot['identity_review']['status'], 'not_applicable')

    def test_failed_background_review_never_loses_the_frame(self):
        with patch.object(self.worker, '_review_scene_geometry', side_effect=RuntimeError('boom')):
            result = self._upload(self.ids[0], 122)
            self.worker.run_advisory_review(result['generation_id'])
        snapshot = self._snapshot(result['generation_id'])
        self.assertNotIn('advisory_review_pending', snapshot)
        self.assertEqual(snapshot['composition_review']['status'], 'unverified')
        self.assertTrue(self.service.db.one('SELECT asset_id FROM generations WHERE id=?',
                                            (result['generation_id'],))['asset_id'])

    def test_background_review_runs_only_once_and_ignores_other_frames(self):
        geometry, identity = self._fake_reviews()
        with geometry as geo, identity:
            result = self._upload(self.ids[0], 123)
            self.assertIsNotNone(self.worker.run_advisory_review(result['generation_id']))
            self.assertIsNone(self.worker.run_advisory_review(result['generation_id']))
            self.assertIsNone(self.worker.run_advisory_review('missing'))
        self.assertEqual(geo.call_count, 1)

    def test_required_checks_still_reject_before_saving(self):
        from imagegen.domain import DomainError
        with patch.object(self.worker, '_validate_matte', side_effect=DomainError('matte', 422)):
            with self.assertRaises(DomainError):
                self._upload(self.ids[0], 124)
        generations = self.service.db.all(
            "SELECT id FROM generations WHERE scene_id=? AND state='succeeded' AND snapshot LIKE '%advisory_review_pending%'",
            (self.ids[0],))
        self.assertEqual(generations, [])

    def test_synchronous_mode_is_unchanged(self):
        geometry, identity = self._fake_reviews()
        with geometry as geo, identity as ident:
            result = self._upload(self.ids[0], 125, defer=False)
        self.assertEqual((geo.call_count, ident.call_count), (1, 1))
        snapshot = self._snapshot(result['generation_id'])
        self.assertNotIn('advisory_review_pending', snapshot)
        self.assertEqual(snapshot['composition_review']['status'], 'not_flagged')

    def test_slow_review_does_not_serialize_parallel_uploads(self):
        validators = threading.Barrier(len(self.ids), timeout=10)

        def check_overlap(_snapshot, _pixels):
            # A serialized upload cannot enter both validators before either exits.
            validators.wait()

        results, errors = [], []

        def run(scene_id, shade):
            try:
                results.append(self.service.upload_scene_image(
                    scene_id, self._new_image(shade), image_validator=check_overlap))
            except Exception as error:  # pragma: no cover - reported below
                errors.append(error)
        threads = [threading.Thread(target=run, args=(sid, 130 + i)) for i, sid in enumerate(self.ids)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)


if __name__ == '__main__':
    unittest.main()
