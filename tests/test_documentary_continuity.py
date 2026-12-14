import unittest

from imagegen.documentary_continuity import asset_bindings, describe, prepare_frames
from imagegen.science_planner import Asset, Shot


def frames_for(*quotes):
    story = ' '.join(quotes)
    frames, start = [], 0
    for n,quote in enumerate(quotes,1):
        frames.append(dict(n=n,narration=quote,source_start=start,source_end=start+len(quote)))
        start += len(quote)+1
    prepare_frames(frames,story)
    return frames


def shot(frame, key, focus, function='observation'):
    return Shot(n=frame['n'],layout='hero_caption',function=function,representation='literal',
                focus=focus,support_quote=frame['narration'],headline='Заголовок',
                asset_keys=[key])


class DocumentaryContinuityTests(unittest.TestCase):
    def test_naval_references_are_local_and_comparisons_do_not_change_the_submarine(self):
        frames = frames_for(
            'На горизонте ни одного корабля.',
            'Из глубины выходит рубка.',
            'Всплыла подводная лодка проекта 941 «Акула».',
            'Для запуска открывались крышки шахт.',
            'На смену пришли ракетоносцы проекта 955 «Борей».',
            'Их водоизмещение вдвое меньше, чем у «Акулы».',
            'Флот получил подводную лодку «Белгород».',
            'Она превзошла «Акулу» по длине корпуса.')
        self.assertNotIn('subject_anchor',frames[0])
        self.assertIn('941',frames[1]['subject_anchor'])
        self.assertIn('941',frames[3]['subject_anchor'])
        self.assertIn('955',frames[5]['subject_anchor'])
        self.assertIn('«Белгород»',frames[7]['subject_anchor'])
        bad = Asset(key='main',identity='Крышка шахты',subject='Крышка шахты на суше',
                    view='вид сбоку',state='открыта')
        plan = shot(frames[3],'main','Открывается крышка')
        prompt = describe(bad,frames[3],plan,'основной план')
        self.assertIn('на корпусе: подводная лодка проекта 941',prompt)
        self.assertNotIn('на суше',prompt)
        self.assertIn('Для запуска открывались крышки шахт.',prompt)

    def test_different_actions_cannot_keep_using_the_same_mismatched_asset(self):
        frames=frames_for('Медный чайник стоит на плите.','У него поднимается крышка.',
                          'Потом медный чайник сняли с плиты.')
        asset=Asset(key='kettle',identity='медный чайник',subject='Чайник неподвижно стоит на плите',
                    view='общий план',state='стоит на плите')
        shots=[shot(frames[0],'kettle','Чайник на плите'),
               shot(frames[1],'kettle','Движение крышки','mechanism'),
               shot(frames[2],'kettle','Чайник снят с плиты')]
        assets,bindings=asset_bindings(frames,shots,{'kettle':asset})
        self.assertEqual(len(assets),3)
        self.assertEqual(len({s.asset_keys[0] for s in shots}),3)
        self.assertEqual({item.identity for item in assets.values()},{'медный чайник'})
        key=shots[1].asset_keys[0]
        prompt=describe(assets[key],*bindings[key])
        self.assertIn('У него поднимается крышка.',prompt)
        self.assertIn('Медный чайник стоит на плите.',prompt)
        self.assertNotIn('Чайник неподвижно стоит на плите',prompt)
