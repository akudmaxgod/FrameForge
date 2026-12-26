import unittest

from imagegen.domain import DomainError
from tests import test_flow_admission_release as base


class LatePictureTests(base.AdmissionReleaseTests):
    """Flow reported a failure, then delivered the picture after all."""

    def test_missing_frame_takes_a_late_picture(self):
        for index, code in enumerate(('ERR_GEN_FAILED', 'FLOW_BUSY', 'FLOW_RATE_LIMIT')):
            with self.subTest(code):
                request = f'late-{index}'
                self.reserve(request)
                self.admission.fail('s', request, code)
                self.admission.validate('s', request)
                self.admission.finish('s', request, 'uploaded')
                self.assertEqual(self.states()[request], 'uploaded')

    def test_frame_with_a_picture_and_unknown_requests_still_refuse(self):
        self.reserve('late')
        self.admission.fail('s', 'late', 'ERR_GEN_FAILED')
        with self.assertRaises(DomainError):
            self.admission.validate('s', 'never-issued')
        scene = {**self.admission.service.scene('s'), 'active_generation_id': 'g'}
        self.admission.service.scene = lambda _id: scene
        with self.assertRaises(DomainError):
            self.admission.validate('s', 'late')


if __name__ == '__main__':
    unittest.main()
