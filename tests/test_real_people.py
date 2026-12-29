import unittest

from imagegen.domain import compile_flow_prompt
from imagegen.real_people import any_real, find_photos, likeness
from imagegen.script_analysis.schemas import Character
from imagegen.subject_policy import enrich


def fake_api(search, entities):
    def api(params):
        if params['action'] == 'wbsearchentities':
            return {'search': [{'id': q} for q in search.get(params['language'], [])]}
        return {'entities': entities}
    return api


def entity(*, human=True, image=None, label='Иван Ефремов', born='+1907-04-22T00:00:00Z'):
    claims = {'P31': [{'mainsnak': {'datavalue': {'value': {'id': 'Q5' if human else 'Q7725634'}}}}]}
    if image:
        claims['P18'] = [{'mainsnak': {'datavalue': {'value': image}}}]
    claims['P569'] = [{'mainsnak': {'datavalue': {'value': {'time': born}}}}]
    return {'labels': {'ru': {'value': label}}, 'descriptions': {'ru': {'value': 'писатель'}}, 'claims': claims}


class RealPeopleTest(unittest.TestCase):
    def test_analysis_schema_accepts_real_and_fictional_people(self):
        base = dict(id='ch_1', name='Ефремов', aliases=[], role='minor', description='d', arc='a')
        self.assertEqual(Character(**base).real_person, '')
        self.assertIsNone(Character(**base, real_person=None).real_person)
        self.assertEqual(Character(**base, real_person='Иван Антонович Ефремов').real_person, 'Иван Антонович Ефремов')

    def test_real_person_flag_travels_from_cast_bible(self):
        bible = {'ch_1': {'cast_id': 'ch_1', 'real_person': 'Иван Антонович Ефремов'}, 'ch_2': {'cast_id': 'ch_2', 'real_person': ''}}
        people = enrich([{'name': 'Ефремов', 'cast_id': 'ch_1'}, {'name': 'Фай Родис', 'cast_id': 'ch_2'}], bible)
        self.assertEqual(people[0]['real_person'], 'Иван Антонович Ефремов')
        self.assertFalse(people[1].get('real_person'))
        self.assertIn('real historical person Иван Антонович Ефремов', likeness(people[0]))
        self.assertEqual(likeness(people[1]), '')
        self.assertTrue(any_real(people))

    def test_only_people_with_a_photo_are_offered(self):
        api = fake_api({'ru': ['Q1', 'Q2', 'Q3']}, {
            'Q1': entity(image='Ефремов 1925.jpg'),
            'Q2': entity(image=None),
            'Q3': entity(human=False, image='Book.jpg', label='Час быка'),
        })
        found = find_photos('Иван Ефремов', api=api)
        self.assertEqual([x['qid'] for x in found], ['Q1'])
        self.assertEqual(found[0]['years'], '1907')
        self.assertTrue(found[0]['thumb'].startswith('https://commons.wikimedia.org/wiki/Special:FilePath/'))

    def test_falls_back_to_english_search(self):
        api = fake_api({'ru': [], 'en': ['Q9']}, {'Q9': entity(image='A.jpg', label='Yuri Andropov')})
        self.assertEqual([x['qid'] for x in find_photos('Yuri Andropov', api=api)], ['Q9'])

    def test_scene_prompt_allows_real_likeness_only_when_a_real_person_is_present(self):
        project = {'style': 'Cinematic photorealism, natural light', 'mode': 'characters', 'locations': [],
                   'cast_bible': {'ch_1': {'cast_id': 'ch_1', 'real_person': 'Иван Антонович Ефремов'}}}
        scene = {'beat': 'Ефремов writes at his desk.', 'visible_people': True, 'characters': ['Ефремов']}
        real = compile_flow_prompt(project, scene, characters=[{'name': 'Ефремов', 'cast_id': 'ch_1', 'entity_type': 'human', 'description': 'писатель'}])
        self.assertIn('Real documented people keep their real likeness', real)
        self.assertNotIn('Original fictional character, no celebrities', real)
        fictional = compile_flow_prompt({**project, 'cast_bible': {}}, scene,
                                        characters=[{'name': 'Ефремов', 'cast_id': 'ch_1', 'entity_type': 'human', 'description': 'писатель'}])
        self.assertIn('Original fictional character, no celebrities', fictional)


    def test_portrait_of_a_real_person_asks_for_their_documented_likeness(self):
        from imagegen.service import Service
        service = object.__new__(Service)
        person = {'id': 'c1', 'name': 'Ефремов', 'cast_id': 'ch_1', 'entity_type': 'human',
                  'description': 'Советский писатель-фантаст, мужчина 60 лет.'}
        project = {'mode': 'characters', 'style': 'Cinematic photorealism, natural light',
                   'cast_bible': {'ch_1': {'cast_id': 'ch_1', 'real_person': 'Иван Антонович Ефремов'}}}
        real = service.casting_snapshot(project, person, profile={'test': True})['prompt']
        self.assertIn('real historical person Иван Антонович Ефремов', real)
        self.assertNotIn('Completely fictional original character', real)
        self.assertNotIn('Turn every stated trait', real)
        self.assertEqual(real.count('real historical person'), 1)
        fictional = service.casting_snapshot({**project, 'cast_bible': {}}, person, profile={'test': True})['prompt']
        self.assertIn('Completely fictional original character', fictional)
        self.assertIn('Turn every stated trait', fictional)

    def test_settings_switch_off_draws_everyone_as_fictional(self):
        from imagegen import real_people
        project = {'style': 'Cinematic photorealism, natural light', 'mode': 'characters', 'locations': [],
                   'cast_bible': {'ch_1': {'cast_id': 'ch_1', 'real_person': 'Иван Антонович Ефремов'}}}
        scene = {'beat': 'Ефремов writes at his desk.', 'visible_people': True, 'characters': ['Ефремов']}
        chars = [{'name': 'Ефремов', 'cast_id': 'ch_1', 'entity_type': 'human', 'description': 'писатель'}]
        real_people.set_enabled(False)
        try:
            prompt = compile_flow_prompt(project, scene, characters=chars)
            self.assertIn('Original fictional character, no celebrities', prompt)
            self.assertEqual(likeness({'real_person': 'Юрий Андропов'}), '')
        finally:
            real_people.set_enabled(True)
        self.assertIn('Real documented people keep their real likeness', compile_flow_prompt(project, scene, characters=chars))

    def test_story_years_reads_digits_and_russian_words(self):
        from imagegen.real_people import story_years, target_year
        text = 'В июле тысяча девятьсот семидесятого года; в тысяча девятьсот восемьдесят девятом; в 1972 году.'
        self.assertEqual(sorted(story_years(text)), [1970, 1972, 1989])
        self.assertEqual(target_year(text), 1972)
        self.assertEqual(story_years('тысяча девятьсот девятнадцатого'), [1919])
        self.assertIsNone(target_year('Однажды в далёкой галактике.'))

    def test_namesake_not_alive_in_story_years_is_skipped(self):
        from imagegen.real_people import choose_person
        def api(params):
            if params['action'] == 'wbsearchentities':
                return {'search': [{'id': 'Q2'}, {'id': 'Q1'}]}
            human = {'P31': [{'mainsnak': {'datavalue': {'value': {'id': 'Q5'}}}}]}
            born = lambda y: [{'mainsnak': {'datavalue': {'value': {'time': f'+{y}-01-01T00:00:00Z'}}}}]
            return {'entities': {
                'Q2': {'labels': {'ru': {'value': 'Иван Ефремов'}}, 'claims': {**human, 'P569': born(1867), 'P570': born(1933)}},
                'Q1': {'labels': {'ru': {'value': 'Иван Ефремов'}}, 'claims': {**human, 'P569': born(1907), 'P570': born(1972)}}}}
        self.assertEqual(choose_person('Иван Ефремов', 1970, api=api)['qid'], 'Q1')

        # A retrospective story (events of 1970, an article of 1989): each person
        # gets the story years of their own life; a namesake with no death date
        # is not taken as alive at 121.
        def api2(params):
            if params['action'] == 'wbsearchentities':
                return {'search': [{'id': 'Q3'}, {'id': 'Q4'}]}
            human = {'P31': [{'mainsnak': {'datavalue': {'value': {'id': 'Q5'}}}}]}
            born = lambda y: [{'mainsnak': {'datavalue': {'value': {'time': f'+{y}-01-01T00:00:00Z'}}}}]
            return {'entities': {
                'Q3': {'labels': {'ru': {'value': 'Ефремов'}}, 'claims': {**human, 'P569': born(1867)}},
                'Q4': {'labels': {'ru': {'value': 'Андропов'}}, 'claims': {**human, 'P569': born(1914), 'P570': born(1984)}}}}
        person = choose_person('x', [1970, 1970, 1988, 1989], api=api2)
        self.assertEqual((person['qid'], person['year']), ('Q4', 1970))

    def test_photo_is_taken_only_from_the_story_years(self):
        from pathlib import Path
        from unittest.mock import patch
        from imagegen.service import Service
        from imagegen.real_people import photo_candidates
        person = {'names': ['Юрий Андропов', 'Yuri Andropov'], 'images': ['Yuri Andropov 1945.jpg'], 'born': 1914}
        files = [
            {'file': 'Andropov (cropped).jpg', 'width': 900, 'height': 1200, 'year': 1974},
            {'file': 'Andropov 1968.jpg', 'width': 900, 'height': 1200, 'year': 1968},
            {'file': 'Andropov with Brezhnev.jpg', 'width': 1600, 'height': 900, 'year': 1970},   # group, wide
            {'file': 'Andropov House.jpg', 'width': 900, 'height': 1200, 'year': 1970},            # a building
            {'file': 'Yuri Andropov - Speeches.jpg', 'width': 900, 'height': 1300, 'year': 1970},  # a book
            {'file': 'Tulaev 1.jpg', 'width': 900, 'height': 1200, 'year': 1970},                  # someone else
        ]
        self.assertEqual(photo_candidates(person, 1970, files=files), ['Andropov (cropped).jpg', 'Andropov 1968.jpg'])
        young = {'names': ['Иван Ефремов'], 'images': ['Иван Ефремов 1925 cropped.jpg'], 'born': 1907}
        self.assertEqual(photo_candidates(young, 1970, files=[]), [])
        self.assertEqual(photo_candidates(young, None, files=[]), ['Иван Ефремов 1925 cropped.jpg'])

    def test_posters_and_printed_art_are_not_taken_as_portraits(self):
        import io
        from PIL import Image
        from imagegen.real_people import looks_like_photo, photo_candidates
        def png(colour):
            out = io.BytesIO(); Image.new('RGB', (200, 260), colour).save(out, format='PNG'); return out.getvalue()
        poster = Image.new('RGB', (200, 260), (220, 30, 30))
        poster.paste((240, 235, 220), (0, 130, 200, 260))
        out = io.BytesIO(); poster.save(out, format='PNG')
        self.assertFalse(looks_like_photo(out.getvalue()))
        self.assertTrue(looks_like_photo(png((120, 110, 100))))  # a muted, photo-like image
        person = {'names': ['Владимир Ленин', 'Vladimir Lenin'], 'images': [], 'born': 1870}
        files = [{'file': f, 'width': 900, 'height': 1200, 'year': 1918} for f in (
            'Lenin Plakat 1918.jpg', 'Ленин плаката 1918.jpg', 'Lenin propaganda 1918.jpg', 'Lenin 1918.jpg')]
        self.assertEqual(photo_candidates(person, 1918, files=files), ['Lenin 1918.jpg'])

    def test_papers_and_pictures_without_a_face_are_no_portrait(self):
        from imagegen.domain import DomainError
        from pathlib import Path
        from unittest.mock import patch
        from imagegen.service import Service
        from imagegen.real_people import photo_candidates
        person = {'names': ['Николай Вавилов'], 'images': ['Вавилов аттестат 1906.jpg', 'Вавилов 1906.jpg']}
        self.assertEqual(photo_candidates(person, 1906, files=[]), ['Вавилов 1906.jpg'])
        service = Service.__new__(Service)
        service.root = Path('.')
        service.settings = lambda: {}
        with patch('imagegen.real_people.download_photo', return_value=b'x'), \
                patch('imagegen.real_people.looks_like_photo', return_value=True), \
                patch('imagegen.real_people.has_face', return_value=False):
            with self.assertRaisesRegex(DomainError, 'не видно лица'):
                service.use_real_photo('c', 'f.jpg', 'Имя', require_photo=True)

    def test_auto_photo_runs_once_per_real_person_and_falls_back_when_no_photo(self):
        import json, shutil, tempfile
        from pathlib import Path
        from unittest import mock
        from imagegen import real_people
        from imagegen.domain import DomainError
        from imagegen.service import Service
        root = Path(tempfile.mkdtemp())
        try:
            service = Service(root)
            pid = service.create_project(dict(title='Real', story='В тысяча девятьсот семидесятом году Андропов и Ефремов.',
                                              mode='dynamic', style='Cinematic photorealism'))['id']
            with service.db.transaction() as c:
                for cid, cast, name in (('a', 'ch_1', 'Андропов'), ('e', 'ch_2', 'Ефремов'), ('f', 'ch_3', 'Фай Родис')):
                    c.execute('INSERT INTO characters(id,project_id,name,description,wardrobe,cast_id) VALUES(?,?,?,?,?,?)',
                              (cid, pid, name, 'человек', '{}', cast))
                c.execute('UPDATE projects SET cast_bible=? WHERE id=?', (json.dumps({
                    'ch_1': {'cast_id': 'ch_1', 'real_person': 'Юрий Андропов'},
                    'ch_2': {'cast_id': 'ch_2', 'real_person': 'Иван Ефремов'}}), pid))
            people = {'Юрий Андропов': {'label': 'Юрий Андропов', 'photos': ['group.jpg', 'Andropov 1968.jpg']},
                      'Иван Ефремов': {'label': 'Иван Ефремов', 'photos': []}}
            years, used = [], []
            def choose(name, story):
                years.append(sorted(story))
                return people[name]
            def use(cid, file_name, label, require_photo=False):
                self.assertTrue(require_photo)  # the automatic search never locks a poster
                if file_name == 'group.jpg':
                    raise DomainError('несколько персонажей', 422)
                used.append((cid, file_name, label))
                seen.append(dict(service.detail(pid)['real_photo_progress']))
            seen = []
            with mock.patch.object(real_people, 'choose_person', choose), \
                 mock.patch.object(real_people, 'photo_candidates', lambda person, year: person['photos']), \
                 mock.patch.object(service, 'use_real_photo', use):
                first = service.auto_real_photos(pid, pause=0)
                self.assertEqual(seen, [{'running': True, 'done': 0, 'total': 2, 'name': 'Юрий Андропов'}])
                self.assertEqual(service.detail(pid)['real_photo_progress'],
                                 {'running': False, 'done': 2, 'total': 2, 'name': ''})
                second = service.auto_real_photos(pid, pause=0)
            self.assertEqual(years, [[1970], [1970]])
            self.assertEqual(used, [('a', 'Andropov 1968.jpg', 'Юрий Андропов')])
            self.assertEqual({r['name']: r['photo'] for r in first}, {'Юрий Андропов': 'Andropov 1968.jpg', 'Иван Ефремов': None})
            self.assertEqual(second, [])  # each person is looked up once
            real_people.set_enabled(False)
            try:
                self.assertEqual(service.auto_real_photos(pid, pause=0), [])
            finally:
                real_people.set_enabled(True)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_analysis_starts_photo_lookup_when_the_project_has_real_people(self):
        import json, shutil, tempfile
        from pathlib import Path
        from unittest import mock
        from imagegen.service import Service
        from imagegen.worker import Worker
        root = Path(tempfile.mkdtemp())
        try:
            service = Service(root)
            pid = service.create_project(dict(title='Real', story='В 1970 году.', mode='dynamic', style='Cinematic photorealism'))['id']
            with service.db.transaction() as c:
                c.execute('INSERT INTO characters(id,project_id,name,description,wardrobe,cast_id) VALUES(?,?,?,?,?,?)',
                          ('a', pid, 'Андропов', 'человек', '{}', 'ch_1'))
            worker = object.__new__(Worker)
            worker.service = service
            with mock.patch('threading.Thread') as thread:
                worker._start_real_photos(pid)
                thread.assert_not_called()  # nobody real yet
                with service.db.transaction() as c:
                    c.execute('UPDATE projects SET cast_bible=? WHERE id=?',
                              (json.dumps({'ch_1': {'cast_id': 'ch_1', 'real_person': 'Юрий Андропов'}}), pid))
                worker._start_real_photos(pid)
                thread.assert_called_once()
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
