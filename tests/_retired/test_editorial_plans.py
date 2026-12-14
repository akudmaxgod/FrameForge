import copy
import concurrent.futures
import json
import tempfile
import unittest

from imagegen.db import dump
from imagegen.domain import DomainError
from imagegen.editorial_plans import EditorialPlans
from imagegen.server import Application
from imagegen.source_catalog import SourceCatalog
from imagegen.forgotten_cities.event_context import for_source


class EditorialPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Application(self.temp.name)
        self.service = self.app.service
        self.plans = EditorialPlans(self.service)
        self.story = 'Во втором веке строители могли вырубить пещеры.'
        self.channel = self.service.create_channel({'name':'Editorial fixture','profile_type':'forgotten_cities'})
        self.project = self.service.create_project({'title':'Editorial fixture','story':self.story,
            'channel_profile_id':self.channel['id'],'mode':'illustration'})
        self.service.import_analysis(self.project['id'], {'characters':[], 'scenes':[
            {'beat':self.story, 'source_quote':self.story, 'source_start':0, 'source_end':len(self.story),
             'location':'Old city','visible_people':0}]}, self.project['version'])
        self.service.save_settings({'source_contract_enabled':True, 'google_queue_enabled':True})
        self.sid = self.service.detail(self.project['id'])['scenes'][0]['id']

    def evidence(self, quote):
        return {'start':self.story.index(quote),'end':self.story.index(quote)+len(quote),'quote':quote}

    def payload(self, **changes):
        return {'mode':'illustrative', 'focus':self.evidence(self.story), 'subject':self.evidence('пещеры'),
                'time_layer':'historical_reconstruction', 'time_evidence':self.evidence('Во втором веке'),
                'roles':['строители'], 'reason':'Возможная функция, отдельное событие не установлено.', **changes}

    def preview(self, **changes):
        return self.plans.preview(self.sid, self.payload(**changes), self.service.scene(self.sid)['current_revision'])

    def apply(self, plan):
        return self.plans.apply(self.sid, plan['id'], plan['document']['base']['revision'])

    def snapshot(self):
        return self.service.scene_snapshot(self.service.scene(self.sid), allow_unlocked=True)






























    def replace_story(self, story):
        self.story=story
        with self.service.db.transaction() as db:
            db.execute('UPDATE projects SET story=?,analysis_metadata=? WHERE id=?',(story,'{}',self.project['id']))
        project=self.service.project(self.project['id'])
        self.service.import_analysis(project['id'],{'characters':[],'scenes':[{'beat':story,'source_quote':story,
            'source_start':0,'source_end':len(story),'location':'Cave'}]},project['version'])
        self.sid=self.service.detail(project['id'])['scenes'][0]['id']





    def test_same_measurement_cannot_transfer_a_door_check_to_a_shaft(self):
        from imagegen.forgotten_cities.structures import build_structure_anchors
        self.replace_story('Диаметр вентиляционных шахт составлял один метр. Диаметр каменных дверей составлял один метр.')
        quote=self.story.split('. ')[0]+'.'
        anchors=[a.to_dict() for a in build_structure_anchors(self.story)]
        project=self.service.project(self.project['id'])
        self.service.import_analysis(project['id'],{'characters':[], 'v3_metadata':{'forgotten_cities':{'anchors':anchors}},
            'scenes':[{'beat':quote,'source_quote':quote,'source_start':0,'source_end':len(quote),'location':'Cave'}]},project['version'])
        self.sid=self.service.detail(project['id'])['scenes'][0]['id']
        catalog=SourceCatalog(self.service)
        bindings=catalog.sync(project['id'],self.service.project(project['id'])['version'])['outcomes']
        door=next(b for b in bindings if catalog.get(b['entry_id'])['document']['source_kind']=='stone_door')
        catalog.record_check(door['entry_id'],1,'один метр','uncertain',[{'url':'https://example.org/door','title':'Door evidence','reason':'Door size uncertain.'}])
        binding=next(b for b in catalog.view(project['id'])['bindings'] if b['anchor_id']==door['anchor_id'])
        catalog.bind(project['id'],door['anchor_id'],door['entry_id'],2,binding['binding_token'])
        payload={'mode':'neutral_detail','focus':self.evidence('вентиляционных шахт'),'subject':self.evidence('шахт'),
            'time_layer':'modern_ruins','roles':[],'reason':'Отдельное изображение вентиляционного ствола.'}
        plan=self.plans.preview(self.sid,payload,self.service.scene(self.sid)['current_revision'])
        self.assertEqual(plan['document']['source_historical_checks'],[])
        self.apply(plan)
        self.assertEqual(self.snapshot()['source_contract']['status'],'bound')






if __name__ == '__main__':unittest.main()
