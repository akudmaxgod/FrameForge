import unittest

from imagegen.scene_continuity import automatic_manifest, picture_sources, previous_shot


def pair(left,right,*,gap=' ',left_data=None,right_data=None):
    story=left+gap+right
    def scene(pos,start,quote,extra):
        return {'id':str(pos),'position':pos,'current_revision':1,
                'data':{'source_start':start,'source_end':start+len(quote),'source_quote':quote,
                        'storyboard_frame':{'semantic_episode':1},**(extra or {})}}
    return story,scene(1,0,left,left_data),scene(2,len(left)+len(gap),right,right_data)


class SceneContinuityTests(unittest.TestCase):
    def test_same_episode_adds_reference_dependency_but_keeps_new_camera(self):
        story,a,b=pair('Хранитель открывает дверь погреба.', 'Дверь скрипит, и он входит.')
        prompt,ref=automatic_manifest(a,'Reverse angle from inside the cellar.')
        self.assertEqual(ref,{'scene_id':'1','position':1,'revision':1})
        self.assertIn('Reverse angle from inside the cellar.',prompt)
        self.assertIn('Do not repeat the composition',prompt)

    def test_the_previous_picture_never_blocks_a_frame_nor_becomes_the_third_one(self):
        story,a,b=pair('Хранитель открывает дверь погреба.', 'Дверь скрипит, и он входит.')
        long='Exact source words. '*179
        self.assertEqual(automatic_manifest(a,long),(long,None))
        self.assertIsNotNone(automatic_manifest(a,'He enters.',attached=1)[1])
        self.assertEqual(automatic_manifest(a,'He enters.',attached=2),('He enters.',None))

    def scenes(self, quotes):
        story, start, scenes = ' '.join(quotes), 0, []
        for n, q in enumerate(quotes, 1):
            scenes.append({'id': str(n), 'position': n, 'current_revision': 1, 'data': {'source_start': start, 'source_end': start+len(q), 'source_quote': q,
                           'storyboard_frame': {'semantic_episode': 1}}})
            start += len(q)+1
        return story, scenes

    def test_long_action_is_drawn_in_groups_not_one_by_one(self):
        story, scenes = self.scenes([f'Он сделал шаг {n}.' for n in range(1, 13)])
        sources = {int(k): v['position'] for k, v in picture_sources(story, scenes).items()}
        self.assertEqual(sources, {2: 1, 3: 2, 4: 2, 5: 2, 6: 2, 7: 2, 8: 7, 9: 7, 10: 7, 11: 7, 12: 7})
        scenes[5]['data']['source_quote'] = 'Другой источник.'
        self.assertEqual({k: v['position'] for k, v in picture_sources(story, scenes).items() if int(k) > 5}, {'8': 7, '9': 8, '10': 8, '11': 8, '12': 8})

    def test_a_picture_with_somebody_who_left_is_not_given(self):
        story, scenes = self.scenes([f'Он сделал шаг {n}.' for n in range(1, 5)])
        for scene, people in zip(scenes, (['Маркус'], ['Маркус', 'Биркин'], ['Маркус'], ['Маркус', 'Биркин'])):
            scene['data']['characters'] = people
        sources = {int(k): v['position'] for k, v in picture_sources(story, scenes).items()}
        self.assertEqual(sources, {2: 1, 3: 1, 4: 2})

    def test_location_time_hypothesis_and_manual_anchors_do_not_leak(self):
        for left_data,right_data,right in (
            ({'location':'Сад'},{'location':'Замок'},'Летит ястреб.'),
            ({'time_layer':'past'},{'time_layer':'present'},'Взгляд на улицу.'),
            ({},{},'Спустя год дверь закрыта.'),
            ({},{},'Представим другой проход.'),
            ({},{'scene_continuity_reference':{'asset_id':'ref'}},'Он продолжает путь.'),
        ):
            with self.subTest(right=right):
                self.assertIsNone(previous_shot(*pair('Дверь открывается.',right,
                    left_data=left_data,right_data=right_data)))

    def test_paragraph_break_requires_explicit_recap(self):
        self.assertIsNone(previous_shot(*pair('Дверь впускает путников.', 'Путники вступают в город.',gap='\n\n')))
        self.assertIsNotNone(previous_shot(*pair('Дверь впускает путников.', 'Так устроен этот проход.',gap='\n\n')))

    def test_rejects_missing_source_or_broken_order(self):
        story,a,b=pair('Дверь открывается.', 'Свет гаснет.')
        b['position']=3
        self.assertIsNone(previous_shot(story,a,b))
        b['position']=2
        b['data']['source_quote']='Другой источник.'
        self.assertIsNone(previous_shot(story,a,b))


if __name__ == '__main__':
    unittest.main()
