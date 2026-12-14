import unittest
from unittest.mock import patch

from imagegen.domain import DomainError
from imagegen.voice_plans import VoicePlans
from tests._retired import test_voice_first_workflow as test_voice_workflow


class NarrationPreservationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_voice_workflow.VoiceWorkflowTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.service, self.workflow, self.pid = self.fixture.service, self.fixture.workflow, self.fixture.pid
        self.fixture.fixture._upload_scene_images(self.pid)
        with patch.object(self.workflow, 'capability', return_value={'ready': True}):
            self.workflow.start(self.pid, {'audio_asset_id': self.fixture.audio['asset_id'], 'preserve_existing': True})
        with patch.object(self.workflow, 'recognize', return_value=self.fixture.asr): self.workflow.prepare(self.pid)
        self.manager = VoicePlans(self.workflow)
        self.plan = self.manager.get(self.pid, self.workflow.get(self.pid)['result']['candidate_plan_id'])

    def test_preview_and_apply_preserve_existing_scene_revisions_and_selected_images(self):
        before = self.service.detail(self.pid)['scenes']
        self.assertFalse(self.plan['apply_blocked_reason'])
        self.manager.apply(self.pid, self.plan['id'])
        after = self.service.detail(self.pid)['scenes']
        for old, new in zip(before, after):
            self.assertEqual(old['id'], new['id'])
            self.assertEqual(old['current_revision'], new['current_revision'])
            self.assertEqual(old['data'], new['data'])
            self.assertEqual(old['active_generation_id'], new['active_generation_id'])
            self.assertEqual(old['video_asset_id'], new['video_asset_id'])
            self.assertFalse(new['stale'])

    def test_applying_twice_is_idempotent(self):
        self.manager.apply(self.pid, self.plan['id'])
        before = self.service.detail(self.pid)
        self.manager.apply(self.pid, self.plan['id'])
        self.assertEqual(self.service.detail(self.pid), before)

    def test_scene_edit_after_preview_rejects_stale_plan(self):
        with self.service.db.transaction() as conn: conn.execute('UPDATE projects SET version=version+1 WHERE id=?', (self.pid,))
        with self.assertRaises(DomainError): self.manager.apply(self.pid, self.plan['id'])

    def test_selected_media_change_after_preview_rejects_plan(self):
        scene = self.service.detail(self.pid)['scenes'][0]
        with self.service.db.transaction() as conn: conn.execute('UPDATE scenes SET active_generation_id=NULL WHERE id=?', (scene['id'],))
        with self.assertRaises(DomainError): self.manager.apply(self.pid, self.plan['id'])

    def test_failed_transaction_rolls_back_scene_positions(self):
        before = [(s['id'],s['position']) for s in self.service.detail(self.pid)['scenes']]
        with patch.object(self.service.editing, 'validate', side_effect=DomainError('Invalid montage')):
            with self.assertRaises(DomainError): self.manager.apply(self.pid, self.plan['id'])
        self.assertEqual(before, [(s['id'],s['position']) for s in self.service.detail(self.pid)['scenes']])
