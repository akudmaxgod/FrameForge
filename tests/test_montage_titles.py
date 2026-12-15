from io import BytesIO
import base64
import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image
from imagegen.domain import DomainError
from imagegen.editing import normalize
from imagegen.montage_titles import TitleOverlay, _source_date, motion, preview, resolve, suggest, validate_titles


def clip(cid, duration=8000, **updates):
    return {'edit_clip_id': cid, 'scene_id': cid, 'trim_in_ms':0, 'trim_out_ms':duration, **updates}


def title(**updates):
    return {'id':'title-a', 'kind':'place', 'text':'Великий Зимбабве', 'subtitle':'',
            'clip_id':'first', 'offset_ms':100, 'duration_ms':3000, **updates}


class MontageTitleTests(unittest.TestCase):
    def test_anchor_follows_reorder_and_stays_inside_shot(self):
        doc = {'clips':[clip('first', 1600), clip('next',8500)], 'audio_tracks':[], 'transitions':[]}
        caps = validate_titles([title()])
        base = normalize(doc)
        expected = resolve(caps, base)[0]
        self.assertEqual((expected['start_ms'], expected['end_ms']), (100, 1600))
        doc['clips'].reverse()
        switched = resolve(caps, normalize(doc))[0]
        self.assertEqual((switched['start_ms'], switched['end_ms']), (8600, 10100))
        doc['clips'][1]['excluded'] = True
        self.assertEqual(resolve(caps, normalize(doc)), [])
        self.assertEqual(caps[0]['duration_ms'], 3000)

    def test_validation_and_shared_cyrillic_artwork(self):
        with self.assertRaises(DomainError):
            validate_titles([title(), title()])
        with self.assertRaises(DomainError):
            validate_titles([title(duration_ms=True)])
        with self.assertRaises(DomainError):
            validate_titles([title(text=' ')])
        data = preview(title(kind='person', text='Гертруда Катон-Томпсон', subtitle='Археолог'))
        image = Image.open(BytesIO(base64.b64decode(data['image'].split(',')[1])))
        self.assertEqual(image.mode,'RGBA')
        self.assertGreater(image.width,300)
        self.assertGreater(data['y'],400)

    def test_timed_pixel_compositing_changes_only_the_title_region(self):
        timeline = normalize({'clips':[clip('first', 3800)]})
        overlay = TitleOverlay([title()],timeline,(1280,720))
        background = np.full((720,1280,3),70,dtype=np.uint8)
        with patch('imagegen.gpu_pixels.cuda',return_value=np):
            self.assertIs(overlay.paint(background,50),background)
            fade = overlay.paint(background,200)
            full = overlay.paint(background,1000)
            self.assertTrue(np.array_equal(full[:430],background[:430]))
            self.assertTrue(np.array_equal(full[:,:64],background[:,:64]))
            self.assertTrue(np.any(full != background))
            self.assertFalse(np.array_equal(fade,full))
            self.assertIs(overlay.paint(background,3150),background)
        pose = motion(resolve([title()],timeline)[0],1000)
        self.assertEqual((pose.opacity,pose.x,pose.y),(1,0,0))

    def test_dragged_plaque_position_is_kept_and_moves_the_pixels(self):
        kept = validate_titles([title(position={'x': 1, 'y': 0})])[0]
        self.assertEqual({'x': 1.0, 'y': 0.0}, kept['position'])
        self.assertNotIn('position', validate_titles([title()])[0])
        for bad in ({'x': 'left', 'y': 0}, {'x': 0}, [0, 0], {'x': float('nan'), 'y': 0}):
            with self.assertRaises(DomainError):
                validate_titles([title(position=bad)])
        self.assertEqual({'x': 1.0, 'y': 0.0}, validate_titles([title(position={'x': 3, 'y': -2})])[0]['position'])
        timeline = normalize({'clips':[clip('first', 3800)]})
        background = np.full((720,1280,3),70,dtype=np.uint8)
        with patch('imagegen.gpu_pixels.cuda',return_value=np):
            default = TitleOverlay([title()],timeline,(1280,720)).paint(background,1000)
            moved = TitleOverlay(validate_titles([title(position={'x': 1, 'y': 0})]),
                                 timeline,(1280,720)).paint(background,1000)
        # Default plaque sits low on the left; the dragged one goes to the top-right corner.
        self.assertTrue(np.array_equal(default[:300],background[:300]))
        self.assertTrue(np.any(moved[:300,-200:] != background[:300,-200:]))
        self.assertTrue(np.array_equal(moved[430:],background[430:]))

    def test_motion_style_persists_and_reveals_pixels_from_left(self):
        caps = validate_titles([title(style='motion')])
        self.assertEqual(caps[0]['style'], 'motion')
        with self.assertRaises(DomainError):
            validate_titles([title(style='unknown')])
        artwork = preview(caps[0])
        self.assertNotEqual(artwork['image'], preview(title())['image'])
        timeline = normalize({'clips':[clip('first')]})
        overlay = TitleOverlay(caps, timeline, (1280, 720))
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        with patch('imagegen.gpu_pixels.cuda', return_value=np):
            column = lambda time: np.where(np.any(overlay.paint(frame, time), axis=(0, 2)))[0]
            self.assertLess(column(240)[-1], column(1000)[-1])
            self.assertEqual(column(3000)[-1], column(1000)[-1])
            self.assertFalse(len(column(3100)))

    def test_documentary_title_stays_over_a_full_footage_replacement(self):
        base=clip('first',4000)
        base['documentary_title']={'kind':'documentary','text':'Глубина и свет','subtitle':'Северное море','at_fraction':.25}
        base['footage_overlay']={**clip('cover',4000),'enabled':True,'source_kind':'footage'}
        timeline=normalize({'clips':[base]})
        cards=resolve([],timeline)
        self.assertEqual(cards[0]['start_ms'],1000)
        with patch('imagegen.gpu_pixels.cuda',return_value=np):
            for w,h in ((640,360),(1280,720),(1920,1080)):
                with self.subTest(size=(w,h)):
                    image=np.full((h,w,3),70,dtype=np.uint8)
                    pixels=TitleOverlay([],timeline,(w,h)).paint(image,1800)
                    self.assertTrue(np.any(pixels!=image))

    def test_source_dates_from_spoken_script(self):
        self.assertEqual(_source_date('В тысяча двести двадцать первом году войско подошло.'), ('1221 год', 2))
        self.assertEqual(_source_date('В начале тринадцатого века прибыла армия.'), ('Начало XIII века', 2))
        self.assertEqual(_source_date('в IV веке до нашей эры')[0], 'IV век до н. э.')
        self.assertIsNone(_source_date('В первом веке существования города.'))
        self.assertIsNone(_source_date('Через семь лет наступила засуха.'))
        self.assertIsNone(_source_date('Это произошло не в 1221 году.'))
        self.assertIsNone(_source_date('Город опустел примерно в XI веке.'))

    def test_suggestions_require_visible_grounded_subjects_and_use_absolute_voice_binding(self):
        quotes = (
            'Исследователи ведут работы у стен Великого Зимбабве.',
            'Археолог Гертруда Катон-Томпсон возглавила раскопки.',
            'Дэвид Рэндалл рассказал о находке издалека.',
            'Дальше они пошли по улице Флит-стрит.',
            'Анна Речная подняла фонарь, освещая дорогу.',
            'Отсюда до следующей деревни было около 20 км.',
            'Дорога долго шла через пустыню.',
            'В 1221 году войско подошло к стенам города.',
            'От одного человека здесь зависело многое.',
        )
        story = ' '.join(quotes)
        states = [
            {'location_ref':'town'}, {'character_ids':['cast-researcher']},
            {'characters':['Дэвид Рэндалл'],'offscreen_characters':['Дэвид Рэндалл']}, {},
            {'character_ids':['cast-anna']}, {}, {}, {}, {},
        ]
        scene_rows = []
        doc = {'clips':[], 'titles':[], 'timing_mode':'voice_fit', 'voice_fit':{'audio_binding':'voice','cues':[]}}
        for index,(source, data) in enumerate(zip(quotes,states)):
            cid = str(index)
            start = story.index(source)
            data.update(source_quote=source,source_start=start,source_end=start+len(source))
            scene_rows.append({'id':cid,'data':json.dumps(data)})
            doc['clips'].append(clip(cid))
            doc['voice_fit']['cues'].append({'clip_id':cid,'quote':source,'start_ms':index*8000,'end_ms':(index+1)*8000})
        db = Mock()
        db.all.side_effect = [
            scene_rows,[{'id':'town','name':'Великий Зимбабве'}],
            [{'id':'person','cast_id':'cast-researcher','name':'Гертруда Катон-Томпсон','description':'Британский археолог.', 'aliases':'[]'},
             {'id':'off','cast_id':'','name':'Дэвид Рэндалл','description':'Историк.','aliases':'[]'},
             {'id':'anna','cast_id':'cast-anna','name':'Анна Речная','description':'Картограф.','aliases':'[]'}],
        ]
        service = SimpleNamespace(db=db,project=lambda _:{'story':story},
                                  editing=SimpleNamespace(get=lambda _:{'revision':7,'document':doc,'timeline':normalize(doc)}))
        baseline = copy.deepcopy(doc)
        with patch('imagegen.montage_voice_fit.audio_binding',return_value='voice'), patch(
                'imagegen.material_search.ai_stock.api_key',return_value=''):
            result = suggest(service,'fixture')
        self.assertEqual(result['revision'],7)
        self.assertEqual([r['title']['text'] for r in result['suggestions']],
                         ['Великий Зимбабве','Гертруда Катон-Томпсон','Улица Флит-стрит','Анна Речная','около 20 км','1221 год'])
        self.assertEqual([r['start_ms'] for r in result['suggestions'][:4]],[120,8120,24120,32120])
        self.assertGreater(result['suggestions'][-2]['start_ms'], 45_000)
        self.assertEqual(result['suggestions'][-1]['title']['kind'], 'date')
        self.assertTrue(all(r['title']['style'] == 'motion' for r in result['suggestions']))
        self.assertTrue(all(r['voice_aligned'] for r in result['suggestions']))
        self.assertEqual(doc,baseline)
