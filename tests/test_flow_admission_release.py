import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from imagegen.flow_admission import FlowAdmission
from imagegen.domain import DomainError

class Service:
    def __init__(self,root): self.root=Path(root);self.revision=1;self.db=SimpleNamespace(one=lambda *_: None)
    def settings(self): return {'google_queue_enabled':True}
    def scene(self,sid): return {'id':sid,'project_id':'project','current_revision':self.revision}
    def google_generation_capacity(self,pid): return {'pending':0}

class AdmissionReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.service=Service(self.temp.name);self.admission=FlowAdmission(self.service)
    def reserve(self,rid,sid='s'):
        with self.admission.db() as db:
            db.execute('INSERT INTO admissions VALUES(?,?,?,?,?,?)',(rid,'project',sid,1,'hash','reserved'))
    def states(self):
        with self.admission.db() as db: return dict(db.execute('SELECT request_id,state FROM admissions'))
    def test_twelve_slots_are_scoped_to_the_active_adapter_project(self):
        for index in range(8):
            self.assertTrue(self.admission.claim(f's{index}', f'r{index}', 1, 'scene')['allowed'])
        older_adapter = self.admission.claim('extra', 'legacy', 1, 'scene',
            adapter_project_id='other', adapter_image_concurrency=12)
        self.assertEqual((older_adapter['state'], older_adapter['limit']), ('capacity_wait', 8))
        for index in range(8, 12):
            self.assertTrue(self.admission.claim(f's{index}', f'r{index}', 1, 'scene',
                adapter_project_id='project', adapter_image_concurrency=12)['allowed'])
        full = self.admission.claim('extra', 'r12', 1, 'scene',
            adapter_project_id='project', adapter_image_concurrency=15)
        self.assertEqual((full['state'], full['limit'], full['reserved']), ('capacity_wait', 12, 12))
        self.admission.finish('s0', 'r0', 'uploaded')
        self.assertTrue(self.admission.claim('extra', 'r12', 1, 'scene',
            adapter_project_id='project', adapter_image_concurrency=12)['allowed'])

    def test_a_frame_with_a_spent_reserve_attempt_can_start_over(self):
        self.assertTrue(self.admission.claim('s','first',1,'scene',recover_unknown=True)['allowed'])
        self.admission.fail('s','first','RESULT_UNKNOWN')
        self.assertEqual(self.admission.claim('s','reserve',1,'scene',recover_unknown=True)['recovery_of'],'first')
        self.admission.fail('s','reserve','RESULT_UNKNOWN')
        self.assertEqual(self.admission.claim('s','third',1,'scene',recover_unknown=True)['state'],'needs_resolution')
        self.reserve('other','another')
        with self.assertRaises(DomainError):self.admission.release_lost('foreign','s',['first'])
        self.assertEqual(self.admission.release_lost('project','s',['first','reserve'])['released'],2)
        fresh=self.admission.claim('s','third',1,'scene',recover_unknown=True)
        self.assertTrue(fresh['allowed']);self.assertIsNone(fresh['recovery_of'])
        self.assertEqual(self.states()['other'],'reserved')
        # The lost picture may still arrive and must not be refused.
        self.admission.validate('s','first')

    def test_a_request_the_bridge_did_not_name_keeps_its_slot(self):
        self.admission.claim('s','live',1,'scene')
        self.assertEqual(self.admission.release_lost('project','s',['elsewhere'])['released'],0)
        self.assertEqual(self.states(),{'live':'reserved'})

    def test_specific_remote_failure_releases_only_that_request(self):
        self.reserve('rejected');self.reserve('unknown')
        self.assertEqual(self.admission.fail('s','rejected','FLOW_SERVICE_UNAVAILABLE')['state'],'failed')
        self.assertEqual(self.states(),{'rejected':'failed','unknown':'reserved'})
    def test_confirmed_codes_supported_but_generic_unknown_and_transport_rejected(self):
        for code in ('ERR_GEN_FAILED','COMPOSITION_REJECTED','FLOW_SERVICE_UNAVAILABLE','ERR_UNSUPPORTED_MODEL','ERR_TOO_MANY_REFS','FLOW_BUSY','PREFLIGHT_REJECTED','NOT_SENT'):
            self.reserve(code);self.admission.fail('s',code,code)
        for code in ('FLOW_UNKNOWN_ERROR','TIMEOUT','NETWORK_ERROR',None):
            self.reserve(str(code))
            with self.assertRaises(DomainError):self.admission.fail('s',str(code),code)
            self.assertEqual(self.states()[str(code)],'reserved')
    def test_busy_retry_uses_a_new_id_and_cannot_release_other_attempts(self):
        self.assertTrue(self.admission.claim('s','first',1,'scene')['allowed'])
        self.assertEqual(self.admission.fail('s','first','FLOW_BUSY')['state'],'busy')
        self.assertFalse(self.admission.claim('s','first',1,'scene')['allowed'])
        self.assertTrue(self.admission.claim('s','next',1,'scene')['allowed'])
        self.admission.fail('s','first','FLOW_BUSY')
        self.admission.validate('s','next')
        self.admission.finish('s','next','uploaded')
        self.assertEqual(self.states(),{'first':'busy','next':'uploaded'})

    def test_busy_replacement_retries_without_repeating_the_unknown_original(self):
        self.assertTrue(self.admission.claim('s','unknown',1,'scene')['allowed'])
        self.admission.fail('s','unknown','RESULT_UNKNOWN')
        self.assertTrue(self.admission.claim('s','fallback-1',1,'scene',recovery_of='unknown')['allowed'])
        self.assertEqual(self.admission.fail('s','fallback-1','FLOW_BUSY')['state'],'busy')
        reopened=FlowAdmission(self.service)
        self.assertTrue(reopened.claim('s','fallback-2',1,'scene',recovery_of='unknown')['allowed'])
        self.assertEqual(reopened.validate('s','fallback-2'),'unknown')
        self.assertEqual(self.states(),{'unknown':'uncertain','fallback-1':'superseded','fallback-2':'reserved'})
        self.assertFalse(reopened.claim('s','extra',1,'scene',recovery_of='unknown')['allowed'])

    def test_repeated_ack_is_idempotent_and_survives_restart(self):
        self.reserve('one');self.admission.fail('s','one','FLOW_SERVICE_UNAVAILABLE')
        reopened=FlowAdmission(self.service)
        self.assertEqual(reopened.fail('s','one','FLOW_SERVICE_UNAVAILABLE')['state'],'failed')
    def test_no_reservation_is_safe_ack_without_creating_rows(self):
        self.assertEqual(self.admission.fail('s','absent','NOT_SENT')['state'],'not_reserved');self.assertEqual(self.states(),{})
    def test_confirmed_old_revision_closes_exact_old_attempt(self):
        self.reserve('old');self.service.revision=2
        self.assertEqual(self.admission.fail('s','old','FLOW_SERVICE_UNAVAILABLE')['state'],'failed')
    def test_wrong_scene_cannot_close_reservation(self):
        self.reserve('one')
        with self.assertRaises(DomainError):self.admission.fail('other','one','FLOW_SERVICE_UNAVAILABLE')
        self.assertEqual(self.states()['one'],'reserved')
    def test_completed_upload_cannot_be_reclassified_as_failed(self):
        self.reserve('one')
        with self.admission.db() as db:db.execute("UPDATE admissions SET state='uploaded' WHERE request_id='one'")
        with self.assertRaises(DomainError):self.admission.fail('s','one','FLOW_SERVICE_UNAVAILABLE')
        self.assertEqual(self.states()['one'],'uploaded')
    def test_prior_upload_only_supersedes_older_reservations(self):
        self.reserve('stale')
        self.assertTrue(self.admission.claim('s','original',1,'scene')['allowed'])
        self.admission.finish('s','original','uploaded')

        self.assertTrue(self.admission.claim('s','regeneration',1,'new staging')['allowed'])
        self.assertTrue(self.admission.claim('other','parallel',1,'scene')['allowed'])
        self.assertEqual(self.states()['stale'],'superseded')
        self.assertEqual(self.states()['regeneration'],'reserved')
        self.admission.finish('s','regeneration','uploaded')

    def test_already_rejected_upload_keeps_its_terminal_outcome(self):
        self.reserve('one');self.admission.finish('s','one','rejected')
        self.assertEqual(self.admission.fail('s','one','COMPOSITION_REJECTED')['state'],'rejected')

if __name__=='__main__':unittest.main()


class LostAttemptTests(AdmissionReleaseTests):
    def test_long_unknown_attempt_is_released_for_a_new_try(self):
        import time
        from unittest import mock
        self.assertTrue(self.admission.claim('s','lost',1,'scene')['allowed'])
        self.admission.fail('s','lost','RESULT_UNKNOWN')
        blocked=self.admission.claim('s','again',1,'scene')
        self.assertEqual(blocked['state'],'needs_resolution')
        later=time.time()+3600
        with mock.patch('imagegen.flow_admission.time.time',return_value=later):
            self.assertTrue(self.admission.claim('s','again2',1,'scene')['allowed'])
        self.assertEqual(self.states()['lost'],'abandoned')
        self.admission.validate('s','lost')  # a late image of the lost try is still accepted
