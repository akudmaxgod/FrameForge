import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from imagegen.documentary import BRIEF, STYLE, automatic_card,prepare_overlay
from imagegen.science_motion import documentary_crop,playback_commands
from imagegen.editing import Editing
from imagegen.science_atlas_render import assemble_project, hydrate, render_video
from imagegen.science_details import prepare
from imagegen.science_plan_reuse import find
from imagegen.science_planner import Plan, source_groups, stage
from imagegen.script_analysis.cache import DiskCache
from imagegen.service import Service
from tests.test_science_atlas import analysis


class DocumentaryTests(unittest.TestCase):
    def test_ambiguous_measurements(self):
        self.assertEqual(automatic_card('Толщина не более 16 мм.', 'Стенка трубы'), ('не более 16 мм','Толщина'))
        self.assertEqual(automatic_card('Толщина от 8 до 16 мм.', 'Стенка трубы')[0], 'от 8 до 16 мм')
        for text in ('Размер не 16 мм.', 'Пластина 12 мм, прокладка 6 мм.', 'Вода течёт вниз.'):
            self.assertEqual(automatic_card(text, 'Деталь'), ('',''))

    def test_graphics_and_motion_follow_existing_source(self):
        from imagegen.science_atlas_render import compile_commands
        base=dict(science_profile='documentary',presentation='visual_first',layout='hero_caption',
                  headline='Водоизмещение',illustrations=[{'asset_id':'main'}])
        plan=compile_commands(prepare_overlay(base,'Это большой корабль. Водоизмещение достигает 48 тысяч тонн.'))
        self.assertEqual(plan['card_value'],'48 тысяч тонн')
        self.assertEqual(automatic_card('Диаметр более семи метров.', 'Диаметр')[0], 'более 7 метров')
        self.assertEqual(automatic_card('Температура не превышает двухсот двадцати пяти градусов.','Температура')[0],'')
        self.assertEqual(automatic_card('Длина достигает двадцати пяти метров.', 'Длина')[0], '25 метров')
        card=next(c for c in playback_commands(plan) if c.get('text')=='48 тысяч тонн')
        self.assertGreater(card['at_ms'],0)
        image=next(c for c in plan['commands'] if c['type']=='image')
        self.assertNotEqual(documentary_crop(plan,image,0,(960,540),(640,360)),
                            documentary_crop(plan,image,6,(960,540),(640,360)))
        branch=prepare_overlay(base,'Кислород получали электролизом воды: электричество разделяло её на кислород и водород.')
        commands=compile_commands(branch)['commands']
        self.assertEqual(sum(c['type']=='line' for c in commands),8)
        self.assertEqual(prepare_overlay({**base,'card_manual':True,'card_value':''},'Масса 48 тысяч тонн.')['card_value'],'')

    def test_project_to_montage_and_edit(self):
        story = ('Настольный макет водовода показывает путь воды от башни к мастерской.\n\n'
                 'В разрезе видна стенка той же трубы толщиной около 16 мм.')
        testcase = self

        class Planner:
            calls = 0

            def ask_json(self, messages, schema, *args, **kwargs):
                self.calls += 1
                if schema is not Plan:
                    return schema(issues=[])
                payload = json.loads(messages[-1]['content'])
                testcase.assertEqual(payload['visual_direction'], BRIEF)
                assets, shots = [], []
                for frame, view in zip(payload['frames'], ('настольный макет','разрез')):
                    key = 'pipe_' + str(frame['n'])
                    assets.append(dict(key=key, subject='Керамический водовод у мастерской', identity='водовод из красной глины',
                                       view=view, state='заполнен водой'))
                    shots.append(dict(n=frame['n'], layout='hero_caption', function='structure', representation='literal',
                                      focus='Устройство водовода', support_quote=frame['narration'], headline='Стенка водовода',
                                      asset_keys=[key], frame_density='single_subject',
                                      single_subject_reason='Форма трубы должна быть хорошо различима по всей длине.'))
                return schema(assets=assets, shots=shots)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            service = Service(root/'data')
            project = service.create_project(dict(title='Водовод', story=story, visual_format='documentary'))
            self.assertEqual((project['visual_format'], project['science_profile'], project['style']), ('science_atlas','documentary',STYLE))
            planner = Planner()
            self.assertEqual(len(source_groups(story)), 2)
            cache = DiskCache(root/'cache')
            plan = stage(analysis(), story, science_profile='documentary', client=planner, cache=cache)
            self.assertEqual(stage(analysis(), story, science_profile='documentary', client=planner, cache=cache)['scenes'], plan['scenes'])
            self.assertEqual(planner.calls, 2)
            result = service.import_analysis(project['id'], prepare(plan), project['version'])
            manifest = service.project_prompts(project['id'])
            for prop, view in zip(manifest['props'], ('настольный макет','разрез')):
                self.assertEqual(prop['aspect_ratio'], '16:9')
                self.assertIn(STYLE, prop['prompt'])
                self.assertIn(view, prop['prompt'])
                self.assertIn('водовод из красной глины', prop['prompt'])
            other = service.create_project(dict(title='Атлас', story=story, visual_format='science_atlas'))
            self.assertIsNone(find(service, other))
            for prop, color in zip(result['props'], ('#695849','#907358')):
                buffer = io.BytesIO()
                Image.new('RGB', (768,432), color).save(buffer, format='PNG')
                service.upload_prop_image(prop['id'], buffer.getvalue(), prop['revision'])
            scene = service.scene(result['scenes'][-1]['id'])
            plan = hydrate(service, scene)
            self.assertTrue(any(c.get('text')=='около 16 мм' for c in plan['commands']))
            previous = service.db.one('SELECT * FROM generations WHERE id=?',(scene['active_generation_id'],))
            snapshot=json.loads(previous['snapshot'])
            snapshot['science_atlas']['documentary_renderer_version']=1
            snapshot['science_atlas']['commands']=[]
            snapshot.pop('science_source_hash')
            self.assertTrue(service._generation_matches_current_scene({**previous,'snapshot':snapshot},scene))
            edited = service.edit_scene(scene['id'], {'documentary_card':{'card_value':'16 мм','card_caption':'Толщина стенки'}}, scene['current_revision'])
            self.assertEqual(edited['data']['source_quote'], scene['data']['source_quote'])
            self.assertEqual(assemble_project(service, project['id'], {scene['id']})['assembled'], 1)
            document = Editing(service).sync(project['id'], {'expected_revision':0})['document']
            texts = [c.get('text') for clip in document['clips'] for c in clip['science_atlas']['commands']]
            self.assertNotIn('Толщина стенки', texts)
            self.assertNotIn('около 16 мм', texts)
            from imagegen.editing import normalize
            from imagegen.montage_titles import TitleOverlay,resolve
            import numpy as np
            timeline=normalize(document)
            title=next(t for t in resolve([],timeline) if t['kind']=='measurement')
            self.assertEqual(title['subtitle'],'Толщина стенки')
            overlay=TitleOverlay([],timeline,(640,360))
            pixels=overlay.paint(np.zeros((360,640,3),dtype='uint8'),title['start_ms']+500).get()
            self.assertGreater(pixels.max(),0)
            import av
            clip = next(c for c in document['clips'] if c['science_atlas'].get('card_value'))
            output = root/'excerpt.mp4'
            render_video(hydrate(service, edited), lambda aid: service.root/service.asset(aid)['path'],
                         output, duration=.5, fps=8, target_size=(640,360))
            with av.open(str(output)) as movie:
                frames = list(movie.decode(video=0))
            self.assertEqual(len(frames), 4)
            # The amber marker is authored locally; neither illustration contains this colour.
            pixels = frames[-1].to_ndarray(format='rgb24').astype('int16')
            amber = (pixels[:,:,0]>180) & (pixels[:,:,0]-pixels[:,:,1]>35) & (pixels[:,:,1]-pixels[:,:,2]>35)
            self.assertGreater(amber[240:340,18:280].sum(), 35)
