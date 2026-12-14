import base64
import copy
import json
import unittest
from unittest.mock import patch
from imagegen.domain import DomainError
from imagegen.editing import normalize
from imagegen.voice_alignment import align_words
from imagegen.voice_timing import timed_frames, verify_plan
from imagegen.voice_workflow import VoiceWorkflow
from tests.test_veo_animation import TestVeoAnimationPlan
from tests.test_montage import wav


class VoiceWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.fixture = TestVeoAnimationPlan(); self.fixture.setUp()
        self.service, self.app = self.fixture.service, self.fixture.app
        self.pid = self.fixture._create_sample_project(2)
        self.audio = self.service.editing.audio(self.pid, {'filename':'voice.wav','data':base64.b64encode(wav()).decode()})
        self.workflow = VoiceWorkflow(self.service, self.app.edit_exports)
        story = self.service.project(self.pid)['story']
        tokens = story.replace('.', '').split()
        self.asr = {'model':'fixture','complete':True,'audio_duration':1,'segments':[{'words':[
            {'word':word,'start':i*.06,'end':i*.06+.045,'probability':.99} for i,word in enumerate(tokens)]}]}

    def tearDown(self):
        self.fixture.tearDown()


    def start(self, **data):
        with patch.object(self.workflow,'capability',return_value={'ready':True}):
            return self.workflow.start(self.pid,{'audio_asset_id':self.audio['asset_id'],**data})

    def prepare(self):
        self.start()
        with patch.object(self.workflow,'recognize',return_value=self.asr):
            self.workflow.prepare(self.pid)










    def test_city_reference_does_not_turn_source_into_interior_or_adobe(self):
        project=self.service.detail(self.pid)
        project['channel_profile_id']='documentary'
        description='Город заложили на равнине. Стены выполнены из обожжённого кирпича.'
        for suffix in ('главный вид','современные руины'):
            with patch.object(self.service.db,'one',return_value={'profile_type':'forgotten_cities'}):
                snapshot=self.service.location_snapshot(project,{'name':'Город — '+suffix,'description':description})
            self.assertIn(description,snapshot['prompt'])
            self.assertIn('broad outdoor view',snapshot['prompt'])
            self.assertNotIn('adobe',snapshot['prompt'])
            self.assertNotIn('inanimate furnishings only',snapshot['prompt'])


if __name__=='__main__':unittest.main()
