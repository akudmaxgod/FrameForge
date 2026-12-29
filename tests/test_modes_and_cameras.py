"""Every mode and every camera does what its description in the interface says."""
import io
import re
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from imagegen.db import dump, now, uid
from imagegen.frame_border import margin, trim, without_margin
from imagegen.panorama_camera import FACES, PROFILES, WIDE, build_plan
from imagegen.service import Service

FRAMES = [('Марта кладёт письмо от брата на прилавок', ['Марта'], 'Лавка'), ('Марта и Олег спорят у прилавка', ['Марта', 'Олег'], 'Лавка'),
          ('Толпа стоит на площади', [], 'Площадь'), ('Пальцы Марты сжимают письмо от брата, крупно', ['Марта'], 'Лавка'),
          ('Старый корабль у причала', [], 'Площадь'), ('Олег бежит по площади', ['Олег'], 'Площадь')]
CAMERAS = ('cinema', 'portrait', 'panorama', 'dynamic')


def project(root, mode, camera, decided=True):
    service = Service(Path(root))
    pid = service.create_project({'title': 'Лавка', 'story': ' '.join(f + '.' for f, _, _ in FRAMES), 'mode': mode, 'style': 'ink illustration',
                                  'camera_mode': camera, 'camera_custom': 'Камера всегда сверху'})['id']
    with service.db.transaction() as db:
        def asset(kind, name, column, size):
            (Path(root) / f'{name}.png').write_bytes(b'x')
            job = service.insert_generation(db, pid, kind, {}, **{f'{column}_id': name, f'{column}_revision': 1})
            db.execute("UPDATE generations SET state='succeeded',asset_id=? WHERE id=?", ('a-' + name, job))
            db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)', ('a-' + name, pid, job, f'{name}.png', name, *size, 1))
        for name, text in (('Марта', 'Женщина тридцати лет, рыжие волосы'), ('Олег', 'Мужчина с бородой')):
            db.execute('INSERT INTO characters(id,project_id,name,description,wardrobe,references_json,locked) VALUES(?,?,?,?,?,?,1)',
                       (name, pid, name, text, '{}', dump({'portrait': 'a-' + name})))
            asset('casting', name, 'character', (512, 512))
        for name, locked in (('Лавка', 1), ('Площадь', 0)):
            db.execute('INSERT INTO locations(id,project_id,name,description,references_json,locked) VALUES(?,?,?,?,?,?)',
                       (name, pid, name, 'Старое место', dump({'environment': 'a-' + name} if locked else {}), locked))
            if locked:
                asset('location', name, 'location', (768, 432))
        start = 0
        for n, (text, cast, place) in enumerate(FRAMES, 1):
            quote, sid = text + '.', uid()
            data = {'source_quote': quote, 'beat': quote, 'source_start': start, 'source_end': start + len(quote), 'characters': cast, 'character_ids': cast,
                    'props': [{'name': 'Кружка', 'visible': True, 'state': 'held', 'holder': 'Марта'}],
                    'location': place, 'location_ref': place, 'location_id': place, 'visible_people': len(cast), 'population_count_basis': 'frame_cast',
                    'population_policy': 'source_reviewed_participants' if cast else 'source_group' if n == 3 else 'object_only'}
            if decided:
                data['frame_cast'] = {'version': 'x', 'when': 'now', 'others': n == 3, 'show': text, 'check': False}
            start += len(quote) + 1
            db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)', (sid, pid, n))
            db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (sid, 1, dump(data), now()))
    return service, pid


class ModesTests(unittest.TestCase):
    def tasks(self, mode, camera='cinema', **more):
        root = TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(root.cleanup)
        service, pid = project(root.name, mode, camera, **more)
        return service, pid, service.project_prompts(pid, automatic_continuity=True)

    def kinds(self, manifest):
        return [sorted(r['name'] for r in s['references']) for s in manifest['scenes']]

    def test_characters_and_dynamic_keep_people_and_known_places(self):
        for mode in ('characters', 'dynamic'):
            _, _, manifest = self.tasks(mode)
            self.assertEqual(self.kinds(manifest), [['Лавка', 'Марта'], ['Марта', 'Олег'] if mode == 'dynamic' else ['Лавка', 'Марта', 'Олег'], [], ['Лавка', 'Марта'], [], ['Олег']], mode)
            self.assertTrue(all(s['ready_for_flow'] for s in manifest['scenes']), mode)
        # Dynamic orders the picture of the place that repeats; it never asks the user for it.
        self.assertEqual([(l['name'], l['locked']) for l in manifest['locations']], [('Лавка', True), ('Площадь', False)])
        self.assertNotIn('Кружка', manifest['scenes'][5]['flow_prompt'])

    def test_illustration_needs_no_references_and_promises_none(self):
        for decided in (True, False):
            service, pid, manifest = self.tasks('illustration', decided=decided)
            self.assertEqual((manifest['characters'], manifest['locations'], self.kinds(manifest)), ([], [], [[]] * 6))
            self.assertEqual(service.detail(pid)['reference_requirements'], [])
            for scene in manifest['scenes']:
                self.assertTrue(scene['ready_for_flow'])
                self.assertNotRegex(scene['flow_prompt'], r'@|attached reference|character reference|attached recurring|from the reference image')
            self.assertIn('Марта: Женщина тридцати лет, рыжие волосы', manifest['scenes'][1]['flow_prompt'])

    def test_objects_mode_is_about_places_and_things(self):
        for camera in CAMERAS:
            service, pid, manifest = self.tasks('objects', camera)
            self.assertTrue(all('is the main subject' in s['flow_prompt'] for s in manifest['scenes']))
            if camera != 'panorama':
                self.assertFalse(any(re.search('reaction shot|medium close-up|over-the-shoulder', s['flow_prompt']) for s in manifest['scenes']), camera)
        # The descriptions promise prepared pictures of the objects: without them the frames wait.
        self.assertFalse(any(s['ready_for_flow'] for s in manifest['scenes']))

    def test_every_camera_reaches_flow_in_every_mode(self):
        for mode in ('characters', 'dynamic', 'objects', 'illustration'):
            shots = {}
            for camera in CAMERAS + ('custom',):
                texts = [s['flow_prompt'] for s in self.tasks(mode, camera)[2]['scenes']]
                shots[camera] = [t.partition('CAMERA: ')[2].partition(';')[0] for t in texts]
                self.assertTrue(all(shots[camera]), (mode, camera))
                self.assertTrue(all(t.count('CAMERA: ') == 1 for t in texts), (mode, camera))
            self.assertTrue(all(s.startswith('Камера всегда сверху') for s in shots['custom']))
            self.assertGreaterEqual(len({tuple(s) for s in shots.values()}), 4, mode)


class CamerasTests(unittest.TestCase):
    PEOPLE = [{'id': n, 'name': n, 'entity_type': 'human', 'description': 'Человек'} for n in ('Марта', 'Олег')]

    def plan(self, camera, pacing='steady', mode='dynamic', count=240):
        actions = ['Марта и Олег спорят у окна', 'Марта складывает вещи', 'Олег бежит к двери', 'Марта кладёт монеты на стол', 'Марта удивлённо поднимает брови',
                   'Марта режет хлеб', 'Марта и Олег обсуждают план', 'Олег завязывает плащ', 'Толпа стоит на площади', 'Город на рассвете', 'Пальцы Марты сжимают кольцо', 'Марта сидит у окна']
        scenes = [{'id': n, 'position': n, 'data': {'source_quote': 'Строка рассказчика', 'characters': [c for c in ('Марта', 'Олег') if c in a],
                   'location': f'Место {n // 20}', 'frame_cast': {'show': a}}} for n in range(count) for a in [actions[n * 7 % 12]]]
        return list(build_plan({'camera_mode': camera, 'camera_pacing': pacing, 'characters': self.PEOPLE, 'mode': mode}, scenes).values())

    def share(self, plan, shots):
        return sum(p['shot'] in shots for p in plan) / len(plan)

    def test_portrait_is_about_faces(self):
        plan = self.plan('portrait')
        self.assertGreater(self.share(plan, FACES), .5)
        self.assertLess(self.share(plan, WIDE), .25)

    def test_panorama_is_about_space_with_people_in_between(self):
        plan = self.plan('panorama')
        self.assertGreater(self.share(plan, WIDE), .5)
        self.assertTrue({'over_shoulder', 'close', 'detail'} <= {p['shot'] for p in plan})

    def test_cinema_is_a_full_mix(self):
        used = Counter(p['shot'] for p in self.plan('cinema'))
        self.assertTrue({'extreme_wide', 'wide', 'medium', 'medium_close', 'close', 'over_shoulder', 'detail'} <= set(used))
        self.assertLess(max(used.values()), 240 * .4)

    def test_dynamic_uses_everything_and_dutch_as_an_accent(self):
        plan = self.plan('dynamic')
        self.assertEqual({p['shot'] for p in plan}, {'extreme_wide', 'wide', 'medium', 'medium_close', 'close', 'extreme_close', 'over_shoulder', 'detail'})
        dutch = [n for n, p in enumerate(plan) if p['angle'] == 'dutch']
        self.assertTrue(0 < len(dutch) < 240 * .2)
        self.assertTrue(all(b - a > 5 for a, b in zip(dutch, dutch[1:])))
        self.assertGreater(sum(p['angle'] == 'low' for p in plan), 240 * .15)
        self.assertTrue(any(a['shot'] in ('close', 'medium_close') and b['shot'] == 'extreme_close' for a, b in zip(plan, plan[1:])))

    def test_no_shot_twice_in_a_row_and_none_without_its_people(self):
        for camera in PROFILES:
            for pacing in ('slow', 'steady', 'fast'):
                plan = self.plan(camera, pacing)
                self.assertFalse([1 for a, b in zip(plan, plan[1:]) if a['shot'] == b['shot']], (camera, pacing))
                self.assertFalse([p for p in plan if p['shot'] == 'over_shoulder' and p['human_count'] < 2 or p['shot'] in FACES and not p['human_count']])
            wide = [self.share(self.plan(camera, pacing), WIDE) for pacing in ('slow', 'steady', 'fast')]
            self.assertGreaterEqual(wide[0], wide[2], camera)

    def test_the_shot_follows_the_described_action_not_the_narration(self):
        frame = {'source_quote': 'Армия атакует город', 'characters': ['Марта'], 'frame_cast': {'show': 'Пальцы Марты сжимают кольцо'}}
        for camera in CAMERAS:
            plan, = build_plan({'camera_mode': camera, 'characters': self.PEOPLE}, [{'id': 1, 'data': frame}]).values()
            self.assertEqual(plan['category'], 'detail', camera)

    def test_a_manual_composition_wins_in_every_camera(self):
        for camera in CAMERAS:
            self.assertEqual(list(build_plan({'camera_mode': camera}, [{'id': 1, 'data': {'source_quote': 'Х', 'frame_composition': {'shot_size': 'close'}}}]).values()), [None])


class MarginTests(unittest.TestCase):
    def picture(self, sheet, inset):
        image = Image.effect_noise((1024, 576), 60).convert('RGB').point(lambda v: v // 2)
        out = Image.new('RGB', (1024, 576), sheet)
        out.paste(image.resize((1024 - 2 * inset, 576 - 2 * inset)), (inset, inset))
        return out

    def test_a_light_margin_is_cut_and_the_size_stays(self):
        image = self.picture('#f3ead8', 12)
        self.assertEqual(margin(image), (12, 12, 12, 12))
        self.assertEqual(trim(image).size, (1024, 576))
        self.assertIsNone(margin(trim(image)))

    def test_ordinary_pictures_stay_byte_for_byte(self):
        snow = Image.new('RGB', (1024, 576), '#f4f6f8'); ImageDraw.Draw(snow).ellipse((400, 200, 600, 400), fill='#334')
        for image in (self.picture('#f3ead8', 0), self.picture('#201810', 12), snow):
            out = io.BytesIO(); image.save(out, 'PNG')
            self.assertEqual(without_margin(out.getvalue()), out.getvalue())


if __name__ == '__main__':
    unittest.main()
