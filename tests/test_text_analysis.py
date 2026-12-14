import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from imagegen import narrative_frame_focus as focus, story_review
from imagegen.story_visual_plan import validate_scenes
from imagegen.worker import Worker, AnalysisPaused


class ReviewReached(Exception):
    pass


class TextAnalysisTests(unittest.TestCase):
    def test_default_review_uses_source_content_without_voice_options(self):
        args=({},'Текст.',object(),Path('unused'))
        with patch('imagegen.story_visual_plan.review_analysis',return_value={'checked':True}) as current, \
                patch('imagegen.legacy_story_review.review_analysis') as legacy:
            self.assertEqual(story_review.review_analysis(*args),{'checked':True})
            current.assert_called_once_with(*args,None)
            legacy.assert_not_called()

    def test_explicit_legacy_caller_remains_compatible(self):
        with patch('imagegen.story_visual_plan.review_analysis') as current, \
                patch('imagegen.legacy_story_review.review_analysis',return_value={'legacy':True}) as legacy:
            self.assertEqual(story_review.review_analysis({},'',None,Path('.'),use_visual_contract=False),{'legacy':True})
            legacy.assert_called_once()
            current.assert_not_called()

    def test_worker_text_route_does_not_read_old_voice_workflow(self):
        for profile in (None, {'profile_type': 'other'}):
            with self.subTest(profile=profile):
                story = 'Рабочий несёт корзину.'
                project = {'id': 'p', 'story': story, 'channel_profile': profile}
                db = Mock()
                db.one.side_effect = AssertionError('Text staging must not query voice workflows')
                service = SimpleNamespace(root=Path('unused'), db=db)
                worker = Worker.__new__(Worker)
                worker.service, worker.db, worker.update = service, db, Mock()
                generation = {'id': 'g', 'project_id': 'p',
                              'snapshot': {'project': project, 'profile': {}}}
                analysis = {'analyzer_version': 'deepseek', 'scenes': []}
                with patch('imagegen.script_analysis.cache.DiskCache.for_data'), \
                     patch('imagegen.script_analysis.compact_staging.stage', side_effect=ReviewReached) as stage:
                    with self.assertRaises(ReviewReached):
                        worker._save_analysis(generation, analysis, 1)
                self.assertEqual(stage.call_args.args[:2], (analysis, story))
                db.one.assert_not_called()


    def test_old_paused_voice_job_does_not_pause_text_review(self):
        def one(sql,params):
            self.assertNotIn('voice_workflows',sql)
            return {'cancel_requested':0}
        worker=Worker.__new__(Worker);worker.db=SimpleNamespace(one=one);worker.stop_event=threading.Event()
        worker._check_source_review({'id':'g','project_id':'p'})

    def test_text_cancellation_still_stops_review(self):
        for row,stop in (({'cancel_requested':1},False),(None,False),({'cancel_requested':0},True)):
            with self.subTest(row=row,stop=stop):
                worker=Worker.__new__(Worker);worker.db=SimpleNamespace(one=lambda *args:row)
                worker.stop_event=threading.Event()
                if stop:worker.stop_event.set()
                with self.assertRaises(AnalysisPaused):worker._check_source_review({'id':'g','project_id':'p'})

    def test_full_source_review_accepts_text_only_across_genres(self):
        cases=[('Рабочий несёт корзину.','корзину',['рабочий'],'human','fact','A worker carrying a basket.'),
               ('Собака тащит сани.','Собака',['собака'],'animal','fact','A dog pulling a sled.'),
               ('Врач не открыл дверь.','дверь',[],'human','negated','A closed door.'),
               ('Почему город опустел?','город',[],'human','question','A still view of the city.')]
        for story,subject,names,kind,status,view in cases:
            with self.subTest(story=story), tempfile.TemporaryDirectory() as folder:
                original={'analyzer_version':'v3','characters':[],'locations':[],'scenes':[
                    {'source_start':0,'source_end':len(story),'source_quote':story,
                     'beat':'Visual enactment of: '+story,'composition':'Setting / Environment',
                     'characters':[],'episodic_people':[],'visible_people':0,'time':'unspecified'}]}
                before=copy.deepcopy(original)
                def request(instructions,items,**kwargs):
                    if kwargs.get('review'):
                        return {'reviews':[{'key':item['key'],'checks':[{'category':category,'verdict':'supported',
                            'evidence':[item['narration']],'reason':'Подтверждено источником.'}
                            for category in focus.CATEGORIES]} for item in items]}
                    return {'frames':[{'key':item['key'],'subject':subject,'action':'Действие или удержание по источнику',
                        'participants':[{'name':name,'kind':kind,'role':'actor','evidence':item['narration']} for name in names],
                        'place':'Место источником не уточнено','period':item['parent']['period'],
                        'time_layer':item['parent']['time_layer'],'state':'Состояние по источнику',
                        'subject_state':'living' if names else 'context','source_status':status,'visual_direction':view,
                        'location_ref':'','required_artifacts':[],'evidence':[item['narration']]} for item in items]}
                request.identity='text-only-test'
                with patch('imagegen.story_visual_plan.request_adapter',return_value=request), \
                        patch('urllib.request.urlopen',side_effect=AssertionError('No real model or ASR requests in this test')):
                    result=story_review.review_analysis(original,story,SimpleNamespace(model='fixture'),Path(folder))
                self.assertEqual(original,before)
                scene=result['scenes'][0]
                self.assertEqual(scene['source_quote'],story)
                self.assertEqual(scene['visual_content']['subject'],subject)
                self.assertEqual(scene['source_status'],status)
                self.assertEqual(scene['visible_people'],len(names) if kind=='human' else 0)
                self.assertNotIn('voice_timing',scene)
                self.assertNotIn('timing',scene['visual_content'])
                validate_scenes(story,result['v3_metadata']['story_visual_plan'],result['scenes'])


if __name__=='__main__':unittest.main()
