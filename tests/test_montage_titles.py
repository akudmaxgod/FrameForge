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
from imagegen.montage_titles import TitleOverlay, motion, preview, resolve, suggest, validate_titles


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
        self.assertEqual(motion(resolve([title()],timeline)[0],1000),(1,0))

    def test_suggestions_require_visible_grounded_subjects_and_use_absolute_voice_binding(self):
        quotes = (
            'Исследователи ведут работы у стен Великого Зимбабве.',
            'Археолог Гертруда Катон-Томпсон возглавила раскопки.',
            'Дэвид Рэндалл рассказал о находке издалека.',
            'Дальше они пошли по улице Флит-стрит.',
        )
        story = ' '.join(quotes)
        states = [
            {'location_ref':'town'}, {'character_ids':['cast-researcher']},
            {'characters':['Дэвид Рэндалл'],'offscreen_characters':['Дэвид Рэндалл']}, {},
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
             {'id':'off','cast_id':'','name':'Дэвид Рэндалл','description':'Историк.','aliases':'[]'}],
        ]
        service = SimpleNamespace(db=db,project=lambda _:{'story':story},
                                  editing=SimpleNamespace(get=lambda _:{'revision':7,'document':doc,'timeline':normalize(doc)}))
        baseline = copy.deepcopy(doc)
        with patch('imagegen.montage_voice_fit.audio_binding',return_value='voice'):
            result = suggest(service,'fixture')
        self.assertEqual(result['revision'],7)
        self.assertEqual([r['title']['text'] for r in result['suggestions']],
                         ['Великий Зимбабве','Гертруда Катон-Томпсон','Улица Флит-стрит'])
        self.assertEqual([r['start_ms'] for r in result['suggestions']],[120,8120,24120])
        self.assertTrue(all(r['voice_aligned'] for r in result['suggestions']))
        self.assertEqual(doc,baseline)
