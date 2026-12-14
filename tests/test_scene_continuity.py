import unittest

from imagegen.scene_continuity import automatic_manifest, previous_shot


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
        prompt,ref=automatic_manifest(story,a,b,'Reverse angle from inside the cellar.')
        self.assertEqual(ref,{'scene_id':'1','position':1,'revision':1})
        self.assertIn('Reverse angle from inside the cellar.',prompt)
        self.assertIn('Do not repeat the composition',prompt)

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
