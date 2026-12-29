import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from imagegen.db import dump, now, uid
from imagegen.place_refs import wanted
from imagegen.service import Service


def picture():
    out = io.BytesIO(); Image.new('RGB', (768, 432), '#a86').save(out, 'PNG')
    return out.getvalue()


class PlaceReferenceTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory(); self.addCleanup(root.cleanup)
        self.service = Service(Path(root.name))
        quotes = ['Он вошёл.', 'Он ждал.', 'Он молчал.', 'Он вышел.']
        self.project = self.service.create_project({'title': 'Лавка', 'story': ' '.join(quotes), 'mode': 'dynamic', 'style': 'ink illustration'})
        pid = self.project['id']
        with self.service.db.transaction() as db:
            for key, name in (('l1', 'Лавка'), ('l2', 'Улица')):
                db.execute('INSERT INTO locations(id,project_id,name,description) VALUES(?,?,?,?)',
                           (key, pid, name, 'Старая лавка, где герой стоит в очереди и спорит с продавцом'))
            start = 0
            for n, q in enumerate(quotes, 1):
                sid, place = uid(), ('l2', 'Улица') if n == 4 else ('l1', 'Лавка')
                data = {'source_quote': q, 'beat': q, 'source_start': start, 'source_end': start + len(q), 'characters': [], 'character_ids': [], 'props': [],
                        'location': place[1], 'location_ref': place[1], 'location_id': place[0], 'population_policy': 'source_unspecified',
                        'frame_cast': {'version': 'x', 'when': 'now', 'others': False, 'show': 'Рука на прилавке', 'check': False,
                                       'around': True, 'things': {'медные весы': 'круглые чаши на цепях'}}}
                start += len(q) + 1
                db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)', (sid, pid, n))
                db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (sid, 1, dump(data), now()))

    def prompts(self):
        return self.service.project_prompts(self.project['id'])

    def test_the_main_place_is_ordered_once_and_goes_to_its_frames(self):
        before = self.prompts()
        self.assertEqual([(l['name'], l['locked'], l['optional']) for l in before['locations']], [('Лавка', False, True)])
        order = before['locations'][0]['prompt']
        self.assertIn('Старая лавка. A believable', order)
        self.assertNotIn('спорит с продавцом', order)
        self.assertIn('usual areas are visible together', order)
        self.assertTrue(all(not s['references'] for s in before['scenes']))
        self.service.upload_location_image('l1', picture())
        after = self.prompts()
        self.assertEqual([l['locked'] for l in after['locations']], [True])
        self.assertEqual([[r['type'] for r in s['references']] for s in after['scenes']], [['location']] * 3 + [[]])
        self.assertIn('IS this place', after['scenes'][0]['flow_prompt'])
        self.assertNotIn('IS this place', after['scenes'][3]['flow_prompt'])
        self.assertNotIn('очереди', after['scenes'][0]['flow_prompt'])
        self.assertIn('медные весы, the same in every frame: круглые чаши', after['scenes'][0]['flow_prompt'])

    def test_two_portraits_go_without_the_place_so_flow_gets_no_extra_sheet(self):
        self.service.upload_location_image('l1', picture())
        import json
        with self.service.db.transaction() as db:
            for key, name in (('c1', 'Мария'), ('c2', 'Иван')):
                db.execute('INSERT INTO characters(id,project_id,name,description) VALUES(?,?,?,?)', (key, self.project['id'], name, 'взрослый человек'))
            for row in db.execute('SELECT r.* FROM scene_revisions r JOIN scenes s ON s.id=r.scene_id WHERE s.project_id=? ORDER BY s.position', (self.project['id'],)).fetchall()[:2]:
                data = json.loads(row['data'])
                people = [('c1', 'Мария'), ('c2', 'Иван')][:2 if not data['source_start'] else 1]
                data.update(characters=[n for _, n in people], character_ids=[i for i, _ in people], visible_people=len(people))
                db.execute('UPDATE scene_revisions SET data=? WHERE scene_id=?', (dump(data), row['scene_id']))
        for key in ('c1', 'c2'):
            self.service.upload_character_portrait(key, picture(), lock=True)
        kinds = [sorted(r['type'] for r in s['references']) for s in self.prompts()['scenes']]
        self.assertIn(['character', 'character'], kinds)
        self.assertIn(['character', 'location'], kinds)
        self.assertTrue(all(len(k) <= 2 for k in kinds), kinds)

    def test_a_town_gets_no_picture_and_people_keep_their_true_size(self):
        self.service.upload_location_image('l1', picture())
        self.assertIn('not from above and not from afar', self.prompts()['locations'][0]['prompt'])
        with self.service.db.transaction() as db:
            db.execute("UPDATE locations SET description='Столица страны с широкими улицами' WHERE id='l1'")
        after = self.prompts()
        self.assertTrue(all(not s['references'] for s in after['scenes']))
        self.assertTrue(all('human height' not in s['flow_prompt'] for s in after['scenes']))
        with self.service.db.transaction() as db:
            db.execute("UPDATE locations SET locked=0 WHERE id='l1'")
        self.assertEqual(wanted(self.service.detail(self.project['id'])), set())

    def test_a_missing_place_picture_never_blocks_the_frames(self):
        detail = self.service.detail(self.project['id'])
        self.assertEqual([r for r in detail['reference_requirements'] if r['kind'] == 'location'], [])

    def camera(self, camera, mode='dynamic'):
        with self.service.db.transaction() as db:
            db.execute('UPDATE projects SET camera_mode=?,mode=? WHERE id=?', (camera, mode, self.project['id']))

    def test_only_cameras_that_show_places_order_their_pictures(self):
        for camera, places in (('cinema', ['Лавка']), ('panorama', ['Лавка']), ('custom', ['Лавка']), ('portrait', []), ('dynamic', [])):
            with self.subTest(camera=camera):
                self.camera(camera)
                self.assertEqual([l['name'] for l in self.prompts()['locations']], places)

    def test_story_with_fixed_people_waits_for_places_only_where_the_camera_shows_them(self):
        from imagegen.character_selection import project_selection
        for camera, kinds in (('cinema', {'location'}), ('portrait', set()), ('dynamic', set())):
            with self.subTest(camera=camera):
                self.camera(camera, 'characters')
                requirements = project_selection(self.service.detail(self.project['id']))['reference_requirements']
                self.assertEqual({r['kind'] for r in requirements}, kinds)
                if not kinds:
                    self.assertTrue(all(s['ready_for_flow'] for s in self.prompts()['scenes']))

    def test_no_order_without_need(self):
        detail = self.service.detail(self.project['id'])
        self.assertEqual(wanted(detail), {'l1'})
        self.assertEqual(wanted({**detail, 'mode': 'characters'}), set())
        self.assertEqual(wanted({**detail, 'scenes': [{**s, 'active_generation_id': 'g'} for s in detail['scenes']]}), set())


if __name__ == '__main__':
    unittest.main()
