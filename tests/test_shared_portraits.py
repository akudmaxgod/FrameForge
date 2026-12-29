import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from imagegen.service import Service
from imagegen.shared_portraits import borrow, borrow_started

STORY = 'Врач осматривает пациента. Сестра держит лампу.'


def png(colour):
    value = io.BytesIO()
    Image.new('RGB', (768, 432), colour).save(value, format='PNG')
    return value.getvalue()


class SharedPortraits(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.service = Service(self.root)
        self.first = self.make('a')
        self.service.upload_character_portrait('a-Врач', png('red'))

    def make(self, key, story=STORY, style='Cinematic photorealism'):
        project = self.service.create_project(dict(title=key, story=story, mode='characters', style=style))['id']
        with self.service.db.transaction() as c:
            for name in ('Врач', 'Сестра'):
                c.execute('INSERT INTO characters(id,project_id,name,description) VALUES(?,?,?,?)',
                          (f'{key}-{name}', project, name, 'Человек в халате.'))
        return project

    def portrait(self, character_id):
        character = self.service.character(character_id)
        return character['locked'], json.loads(character['references_json']).get('portrait')

    def test_ready_frames_of_the_former_look_are_marked_once(self):
        from imagegen.db import dump, now
        from imagegen.old_look import LOOK, redraw, redraw_started
        project = self.make('s', style='Photoreal survival horror film still, lifelike')
        prompts = {'old': 'Photoreal survival horror film still. x', 'new': 'Survival horror video game cutscene. x', 'none': ''}
        with self.service.db.transaction() as c:
            columns = {r['name']: r for r in c.execute('PRAGMA table_info(generations)').fetchall()}
            for n, (key, prompt) in enumerate(prompts.items(), 1):
                c.execute('INSERT INTO scenes(id,project_id,position) VALUES(?,?,?)', (key, project, n))
                c.execute('INSERT INTO scene_revisions VALUES(?,1,?,?)', (key, dump({'frame_cast': {'show': 'x'}}), now()))
                if prompt:
                    row = {name: 0 if 'INT' in r['type'] else '' for name, r in columns.items() if r['notnull'] and r['dflt_value'] is None and not r['pk']}
                    row |= dict(id='g' + key, project_id=project, scene_id=key, purpose='scene', state='succeeded', snapshot=dump({'prompt': prompt}), created_at=now())
                    c.execute(f"INSERT INTO generations({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
                    c.execute('UPDATE scenes SET active_generation_id=? WHERE id=?', ('g' + key, key))
        redraw_started(self.service)
        self.assertEqual(redraw(self.service, project), 0)
        self.assertIsNone(self.service.db.one('SELECT 1 FROM scene_revisions WHERE scene_id=? AND revision=2', ('new',)))
        scene = self.service.scene('old')
        data = scene['data'] if isinstance(scene.get('data'), dict) else json.loads(self.service.db.one('SELECT data FROM scene_revisions WHERE scene_id=? AND revision=2', ('old',))['data'])
        self.assertEqual((data['look'], data['frame_cast']['refined']), (LOOK, 2))

    def test_same_story_takes_the_portrait(self):
        second = self.make('b', STORY.replace('. ', '.\n'))
        self.assertEqual(borrow(self.service, second), 1)
        locked, portrait = self.portrait('b-Врач')
        self.assertTrue(locked)
        asset = self.service.asset(portrait)
        self.assertEqual(asset['project_id'], second)       # its own copy: the first project may be deleted
        self.assertEqual(self.portrait('b-Сестра'), (0, None))
        self.assertEqual(borrow(self.service, second), 0)

    def test_other_story_or_style_takes_nothing(self):
        self.assertEqual(borrow(self.service, self.make('c', 'Совсем другая история про врача.')), 0)
        self.assertEqual(borrow(self.service, self.make('d', style='Watercolour')), 0)

    def test_own_portrait_stays(self):
        second = self.make('e')
        self.service.upload_character_portrait('e-Врач', png('blue'), lock=False)
        self.assertEqual(borrow(self.service, second), 0)
        self.assertEqual(self.portrait('e-Врач'), (0, None))

    def test_start_fills_projects_without_portraits(self):
        self.make('f')
        borrow_started(self.service)
        self.assertTrue(self.portrait('f-Врач')[0])


if __name__ == '__main__':
    unittest.main()
