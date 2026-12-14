import unittest,io,json
import numpy as np
from unittest.mock import patch
from PIL import Image
from tests import test_advisory_image_review as fixture
from imagegen import frame_matte as detector
from imagegen.worker import Worker

class CompositionEvidenceTests(unittest.TestCase):
    setUp=fixture.AdvisoryImageReviewTests.setUp
    def test_regenerate_recovers_saved_candidate_and_revalidates_final_pixels(self):
        import hashlib
        pixels = np.random.default_rng(4).integers(40, 200, (576, 1024, 3), dtype=np.uint8)
        pixels[:9] = 0
        pixels[-71:] = 0
        buffer = io.BytesIO()
        Image.fromarray(pixels).save(buffer, 'PNG')
        raw = buffer.getvalue()
        sha = hashlib.sha256(raw).hexdigest()
        path = self.service.root / 'composition-rejected' / hashlib.sha256(self.sid.encode()).hexdigest()
        path.mkdir(parents=True)
        (path / (sha + '.png')).write_bytes(raw)
        record = dict(scene_id=self.sid, revision=1, image_sha256=sha, prompt='current',
                      details={'code':'COMPOSITION_MATTE'})
        metadata = path / (sha + '.json')
        checked = []
        def validate(snapshot, data):
            with Image.open(io.BytesIO(data)) as image:
                checked.append(detector.detect_matte(image)['detected'])
                Worker._validate_matte(image)
        route = f'/api/scenes/{self.sid}/recover-composition'
        with patch.object(self.service, 'scene_snapshot', return_value={**self.snapshot, 'prompt':'current'}), \
             patch.object(self.app.worker, 'validate_external_scene_image', side_effect=validate):
            for stale in ({'revision':2}, {'prompt':'old'}, {'image_sha256':'bad'}):
                metadata.write_text(json.dumps({**record, **stale}), encoding='utf-8')
                self.assertFalse(self.app.dispatch('POST', route, {'revision':1})['recovered'])
            metadata.write_text(json.dumps(record), encoding='utf-8')
            result = self.app.dispatch('POST', route, {'revision':1})
            self.assertTrue(result['recovered'])
            self.assertEqual(checked, [True, False])
            self.assertTrue(self.app.dispatch('POST', route, {'revision':1})['already_ready'])
            self.assertEqual(self.service.scene(self.sid)['active_generation_id'], self.gid)
            row = self.service.db.one('SELECT snapshot FROM generations WHERE id=?', (self.gid,))
            self.assertEqual(json.loads(row['snapshot'])['format_repair']['kind'], 'matte_crop')

    def test_excessive_crop_and_unconfirmed_edges_are_left_for_review(self):
        buf = io.BytesIO()
        Image.new('RGB', (1024, 576)).save(buf, 'PNG')
        for evidence in ({}, {'detected':True, 'reason':'paired_constant_bands',
                              'edges':[{'side':'top','width':75},{'side':'bottom','width':75}]}):
            self.assertIsNone(detector.repair_matte(buf.getvalue(), evidence))

    def test_thin_matte_is_accepted_unchanged_without_cropping(self):
        a=np.random.default_rng(3).integers(40,200,(576,1024,3),dtype=np.uint8);a[:7]=0;a[-7:]=0
        buf=io.BytesIO();Image.fromarray(a).save(buf,'PNG')
        def validate(snapshot,data):
            with Image.open(io.BytesIO(data)) as image:Worker._validate_matte(image)
        with patch.object(self.service,'scene_snapshot',return_value=dict(self.snapshot)):
            result=self.service.upload_scene_image(self.sid,buf.getvalue(),image_validator=validate)
        row=self.service.db.one('SELECT * FROM generations WHERE id=?',(result['generation_id'],))
        self.assertEqual(row['state'],'succeeded')
        self.assertNotIn('format_repair',json.loads(row['snapshot']))
        asset=self.service.asset(row['asset_id'])
        with Image.open(self.service.root/asset['path']) as saved:
            np.testing.assert_array_equal(np.asarray(saved),a)
    def test_rejected_files_are_bounded_deduplicated_and_never_count_as_ready(self):
        from imagegen.worker import ContentRejectedError
        error=ContentRejectedError('confirmed matte',422)
        error.details={'code':'COMPOSITION_MATTE','retryable':True}
        with patch.object(self.service,'scene_snapshot',return_value=dict(self.snapshot)):
            for n in [0,0,1,2,3,4,5,6,7]:
                buf=io.BytesIO();Image.new('RGB',(1024,576),(80+n,70,60)).save(buf,'PNG')
                with self.assertRaises(ContentRejectedError):
                    self.service.upload_scene_image(self.sid,buf.getvalue(),image_validator=lambda *a: (_ for _ in ()).throw(error))
        evidence=list((self.service.root/'composition-rejected').rglob('*.png'))
        self.assertEqual(len(evidence),6)
        self.assertEqual(len(list((self.service.root/'composition-rejected').rglob('*.json'))),6)
        self.assertFalse(self.service.scene(self.sid).get('active_generation_id'))
        self.assertEqual(self.service.db.one('SELECT state FROM generations WHERE id=?',(self.gid,))['state'],'queued')

