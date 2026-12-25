import copy
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from imagegen.montage_pacing import animate_stills, freeze_scale, smooth_phrase_cuts
from imagegen.montage_semantic import partition, reduce_for_pacing


def spans(story, quotes):
    return [{'start': story.index(q), 'end': story.index(q)+len(q), 'quote': q} for q in quotes]


class MontagePacingTests(unittest.TestCase):
    def test_short_compatible_quote_merges_into_neighbor_without_losing_source(self):
        quotes = ('Шахта стоит у дороги.', 'Путь закрыт.', 'В новом городе построили мост.')
        story = quotes[0]+' '+quotes[1]+'\n\n'+quotes[2]
        clips = [{'edit_clip_id':x,'scene_id':x,'media_type':'video'} for x in 'abc']
        scenes = {'a':{'data':{'location':'Шахта'}},'b':{'data':{'location':'Шахта'}},
                  'c':{'data':{'location':'Новый город'}}}
        kept, lines, boundaries, removed, shifted, conflicts = smooth_phrase_cuts(
            {'clips':clips},clips,spans(story,quotes),[0,4500,5000,8500],story,scenes)
        self.assertEqual([c['edit_clip_id'] for c in kept],['a','c'])
        self.assertEqual(lines[0]['quote'],quotes[0]+' '+quotes[1])
        self.assertTrue(clips[1]['excluded'])
        self.assertEqual(boundaries,[0,5000,8500])
        self.assertEqual((removed[0]['clip_id'],shifted,conflicts),('b',0,[]))

    def test_distinct_event_preserved_and_stretched_only_at_nearby_cut(self):
        quotes = ('Город на берегу.', 'Позднее вспыхнул пожар.', 'Затем прибыли пожарные.')
        story = '\n\n'.join(quotes)
        clips = [{'edit_clip_id':x,'scene_id':x,'media_type':'video'} for x in 'abc']
        doc = {'clips': clips}
        kept, _, boundaries, removed, shifted, conflicts = smooth_phrase_cuts(
            doc,clips,spans(story,quotes),[0,3200,4800,8500],story,{})
        self.assertEqual(len(kept),3)
        self.assertEqual(boundaries,[0,3200,5400,8500])
        self.assertEqual((removed,shifted,conflicts),([],1,[]))
        clips[1]['timing_locked']=True
        result = smooth_phrase_cuts(doc,clips,spans(story,quotes),[0,3200,4800,8500],story,{})
        self.assertEqual(result[-1][0]['code'],'short_story_cut')
        self.assertFalse(clips[1].get('excluded'))

    def test_flash_shot_joins_longer_neighbor_even_across_events(self):
        quotes = ('Город на берегу.', 'Позднее вспыхнул пожар.', 'Затем прибыли пожарные.')
        story = '\n\n'.join(quotes)
        clips = [{'edit_clip_id':x,'scene_id':x,'media_type':'video'} for x in 'abc']
        clips[0]['timing_locked']=True
        kept, _, boundaries, removed, _, conflicts = smooth_phrase_cuts(
            {'clips':clips},clips,spans(story,quotes),[0,3200,3500,8500],story,{})
        self.assertEqual([c['edit_clip_id'] for c in kept],['a','c'])
        self.assertEqual(boundaries,[0,3200,8500])
        self.assertEqual(removed[0]['clip_id'],'b')
        self.assertEqual(conflicts,[])

    def test_semantic_filter_only_drops_weak_shot_when_neighbor_fits_better(self):
        clip_ids = list('abcd')
        doc = {'clips':[{'edit_clip_id':cid} for cid in clip_ids], 'titles':[{'clip_id':'c'}]}
        speech = [[1,0,0],[1,0,0],[0,1,0],[0,1,0]]
        images = [[1,0,0],[0,0,1],[0,0,1],[0,1,0]]
        mapping = {'bindings':[{'asr_confidence':.95,'similarity':s,'start_ms':2000*i,
                                'end_ms':2000*(i+1),'unit_start':i,'unit_end':i+1}
                               for i,s in enumerate((1,0,0,1))]}
        reduced, _, removed = reduce_for_pacing({'document':doc},mapping,images,speech)
        self.assertEqual(removed,['b'])
        self.assertTrue(reduced['document']['clips'][1]['excluded'])
        self.assertFalse(doc['clips'][1].get('excluded'))

    def test_semantic_partition_reserves_readable_shot_time(self):
        speech = [[1,0],[1,0],[0,1],[0,1],[0,1]]
        units = [{'start_ms':i*1250,'end_ms':i*1250+800,'text':'Phrase.'} for i in range(5)]
        units[-1].update(start_ms=4300,end_ms=4900)
        spans, edges, _, _ = partition([[1,0],[0,1]],speech,units,5000,min_shot_ms=2200)
        self.assertTrue(all(edges[b]-edges[a]>=2200 for a,b in spans))
        with self.assertRaisesRegex(Exception,'плавным темпом'):
            partition([[1,0],[0,1]],speech,units,5000,min_shot_ms=3000)

    def test_fitted_stills_and_freeze_tails_animate_without_replacing_source(self):
        service = SimpleNamespace(project=Mock(return_value={}),asset=Mock(return_value={'width':1920,'height':1080,'project_id':'p'}))
        proposal = {'document':{'clips':[
            {'edit_clip_id':'s','media_type':'image','source_image_asset_id':'still'},
            {'edit_clip_id':'v','media_type':'video','source_video_asset_id':'video','hold_last_ms':1500},
        ]}}
        saved = copy.deepcopy(proposal)
        animate_stills(service,'p',proposal)
        still, video = proposal['document']['clips']
        self.assertEqual(still['camera_motion']['preset'],'gentle_push_in')
        self.assertEqual(video['freeze_motion'],'gentle_push_in')
        self.assertEqual(video['source_video_asset_id'],saved['document']['clips'][1]['source_video_asset_id'])
        self.assertEqual(video['hold_last_ms'],1500)
        self.assertEqual(proposal['motion_count'],2)
        slot = {**video,'start_ms':1000,'base_duration_ms':3500}
        self.assertEqual(freeze_scale(slot,3000),1)
        self.assertAlmostEqual(freeze_scale(slot,3750),1.04)
        self.assertAlmostEqual(freeze_scale(slot,4500),1.08)
