import io
import unittest
from unittest.mock import patch

from PIL import Image
from imagegen import worker as worker_module
from imagegen.worker import Worker
from tests import test_veo_animation as fixtures


class PeopleCountOffTests(unittest.TestCase):
    """By default Flow images are not rejected or flagged by people/hand counts."""

    def setUp(self):
        self.assertFalse(worker_module.PEOPLE_COUNT_CHECKS)
        self.fixture = fixtures.TestVeoAnimationPlan(); self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.service = self.fixture.service
        pid = self.fixture._create_sample_project(1)
        scene = self.service.detail(pid)['scenes'][0]
        self.worker = Worker(self.service, runtime=object())
        self.image = Image.new('RGB', (1024, 576), '#687279')
        buf = io.BytesIO(); self.image.save(buf, format='PNG'); self.pixels = buf.getvalue()
        self.snapshot = {'profile': {'width': 1024, 'height': 576}, 'expected_people': 1,
                         'style': 'Cinematic', 'project_id': pid, 'scene_id': scene['id'],
                         'scene_revision': scene['current_revision'],
                         'references': [{'role': 'portrait', 'entity_type': 'human', 'asset_id': 'hero'}]}
        for name, result in (('_has_panel_grid', False), ('_has_embedded_text', False), ('_validate_matte', None),
                             ('_identity_similarity', .9), ('_identity_face_too_small', False)):
            self.enterContext(patch.object(self.worker, name, return_value=result))
        self.counters = [self.enterContext(patch.object(self.worker, name, side_effect=AssertionError('counter used')))
                         for name in ('_detected_face_count', '_detected_person_count', '_detected_hand_count')]

    def test_reference_with_extra_people_is_accepted_without_counting(self):
        for purpose in ('casting', 'location', 'character'):
            self.worker._validate_generated_composition({'purpose': purpose}, dict(self.snapshot), self.image)
        self.assertTrue(all(not counter.called for counter in self.counters))

    def test_scene_keeps_identity_review_and_has_no_people_warning(self):
        self.worker.validate_external_scene_image(self.snapshot, self.pixels)
        self.assertNotIn('composition_review', self.snapshot)
        self.assertIn('identity_review', self.snapshot)
        self.worker._identity_similarity.assert_called_once()


if __name__ == '__main__':
    unittest.main()
