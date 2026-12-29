import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from imagegen.appearance_design import appearance_design
from imagegen.db import dump, now, uid
from imagegen.implied_cast import implied_cast
from imagegen.service import Service


def person(name, role='supporting', portrait=True, **more):
    return {'id': 'id-' + name, 'name': name, 'role': role, 'entity_type': 'human', 'revision': 1,
            'references': {'portrait': 'a-' + name} if portrait else {}, **more}


def frame(position, episode, text, names=(), place='Магазин', status='event', sentence=None, **more):
    return {'position': position, 'data': {
        'characters': list(names), 'location_ref': place, 'population_policy': 'source_unspecified', 'source_quote': text,
        'visible_people': len(names), 'storyboard_frame': {
            'semantic_episode': episode, 'visual_source_context': {'status': status},
            **({'sentence_source': {'quote': sentence}} if sentence else {})}, **more}}


def story(people, episodes, style='Cinematic'):
    """`episodes`: (place, names) of every scene the analyzer returned."""
    return {'style': style, 'characters': people, 'analysis_metadata': {'diagnostics': {'storyboard': {'semantic_episodes': [
        {'location_ref': place, 'character_ids': ['id-' + n for n in names]} for place, names in episodes]}}}}


class ImpliedCastTests(unittest.TestCase):
    def check(self, project, scenes, position):
        return [(c['name'], main) for c, main in implied_cast(project, scenes, next(s for s in scenes if s['position'] == position))]

    def shop(self, **more):
        project = story([person('Покупатель', 'protagonist'), person('Кассир'), person('Очередь', identity_scope='group')],
                        [('Магазин', ['Покупатель', 'Кассир', 'Очередь']), ('Улица', ['Покупатель'])], **more)
        scenes = [frame(1, 1, 'Вы кладёте хлеб на ленту.', ['Покупатель']), frame(2, 1, 'Кассир проводит коробкой.', ['Кассир']),
                  frame(3, 1, 'Может, перепутали коробки.'), frame(4, 1, 'Вы смотрите на экран.', ['Покупатель']),
                  frame(5, 1, 'Один человек переложил корзину.'), frame(6, 2, 'Уже стемнело.', place='Улица')]
        return project, scenes

    def test_a_frame_that_names_nobody_keeps_the_people_of_its_scene_in_any_style(self):
        for style in ('Cinematic', 'Warm Lamplight Explainer, x', 'Marker Whiteboard, x'):
            project, scenes = self.shop(style=style)
            self.assertEqual(self.check(project, scenes, 3), [('Покупатель', True), ('Кассир', False)])
            self.assertEqual(self.check(project, scenes, 6), [('Покупатель', True)])

    def test_a_frame_the_analyzer_decided_gets_nobody_else(self):
        project, scenes = self.shop()
        scenes[2]['data']['frame_cast'] = {'show': 'Крысы бегут по полу', 'when': 'now'}
        self.assertEqual(self.check(project, scenes, 3), [])
        scenes[2]['data']['frame_cast'] = {'show': '', 'absent': ['Кассир']}
        self.assertEqual(self.check(project, scenes, 3), [('Покупатель', True)])

    def test_a_named_frame_gets_only_the_other_person_of_the_moment(self):
        project, scenes = self.shop()
        self.assertEqual(self.check(project, scenes, 4), [('Кассир', False)])

    def test_the_person_of_the_next_scene_is_already_in_the_same_place(self):
        project = story([person('Покупатель', 'protagonist'), person('Кассир')],
                        [('Магазин', ['Покупатель']), ('Магазин', ['Кассир']), ('Улица', ['Покупатель'])])
        scenes = [frame(1, 1, 'Вы кладёте хлеб на ленту.', ['Покупатель']), frame(2, 2, 'Кассир проводит коробкой.', ['Кассир']),
                  frame(3, 3, 'Вы вышли.', ['Покупатель'], 'Улица')]
        self.assertEqual(self.check(project, scenes, 1), [('Кассир', False)])
        self.assertEqual(self.check(project, scenes, 3), [])

    def test_somebody_else_in_the_text_takes_no_heros_part(self):
        project, scenes = self.shop()
        self.assertEqual(self.check(project, scenes, 5)[0], ('Покупатель', False))

    def test_news_and_comparisons_claim_nothing_but_a_condition_stays_in_the_scene(self):
        project, scenes = self.shop()
        for status, sure in (('reported', False), ('comparison', False), ('hypothetical', True)):
            scenes[2]['data']['storyboard_frame']['visual_source_context']['status'] = status
            self.assertEqual(self.check(project, scenes, 3)[0], ('Покупатель', sure))

    def test_several_heroes_are_never_guessed(self):
        project = story([person('Анна', 'protagonist', gender='female'), person('Пётр', gender='male')], [('Дом', ['Анна', 'Пётр'])])
        scenes = [frame(1, 1, 'Анна вошла.', ['Анна'], 'Дом'), frame(2, 1, 'В комнате было темно.', place='Дом'),
                  frame(3, 1, 'Пётр молчал.', ['Пётр'], 'Дом'), frame(4, 1, 'Он ждал ответа.', place='Дом'),
                  frame(5, 1, 'Отец пришёл поздно.', place='Дом')]
        for position in (2, 4, 5):
            self.assertEqual({m for _, m in self.check(project, scenes, position)}, {False})
            self.assertEqual({n for n, _ in self.check(project, scenes, position)}, {'Анна', 'Пётр'})

    def test_the_whole_sentence_and_the_pronoun_must_agree_with_the_only_person(self):
        project = story([person('Пётр', gender='male')], [('Дом', ['Пётр'])])
        def one(text, **more): return self.check(project, [frame(1, 1, text, place='Дом', **more)], 1)
        self.assertEqual(one('Он закрыл дверь.'), [('Пётр', True)])
        self.assertEqual(one('Она закрыла дверь.'), [('Пётр', False)])
        self.assertEqual(one('и долго ждал.', sentence='Старик сел и долго ждал.'), [('Пётр', False)])
        self.assertEqual(one('И пока Джон привыкал к дому,'), [('Пётр', False)])

    def test_nobody_is_added_where_the_analyzer_saw_nobody(self):
        project = story([person('Пётр')], [('Дом', ['Пётр']), ('Пустыня', []), ('Дом', ['Пётр'])])
        self.assertEqual(self.check(project, [frame(1, 2, 'Пески тянулись до горизонта.', place='Пустыня')], 1), [])
        # Same place before and after: the person has not left the room.
        project = story([person('Пётр')], [('Дом', ['Пётр']), ('Дом', []), ('Дом', ['Пётр'])])
        self.assertEqual(self.check(project, [frame(1, 2, 'Часы тикали.', place='Дом')], 1), [('Пётр', True)])

    def test_reviewed_mentioned_and_portraitless_people_stay_out(self):
        project, scenes = self.shop()
        scenes[2] = frame(3, 1, 'Коробка на ленте.', population_policy='object_only')
        self.assertEqual(self.check(project, scenes, 3), [])
        scenes[2] = frame(3, 1, 'О кассире говорили дома.', mentioned_characters=['Кассир'])
        self.assertEqual([n for n, _ in self.check(project, scenes, 3)], ['Покупатель'])
        project['characters'] = [person('Покупатель', 'protagonist', False)]
        self.assertEqual(self.check(project, scenes, 3), [])
        self.assertEqual(self.check({'characters': [person('Покупатель')]}, scenes, 3), [])

    def test_people_of_one_story_never_share_a_color(self):
        made = [appearance_design({'id': str(i), 'name': 'Имя', 'description': 'Человек'}, warm=True, place=i)['features'] for i in range(6)]
        self.assertEqual(len({f[-1].rsplit(' in ', 1)[1] for f in made}), 6)
        self.assertEqual(len({f[0].rsplit(', ', 1)[1] for f in made}), 6)
        worker = appearance_design({'id': 'k', 'name': 'Кассир', 'description': 'Работник магазина'}, warm=True, place=1)
        self.assertIn('work clothes of the job', worker['features'][-1])


class FlowTaskTests(unittest.TestCase):
    def test_the_portrait_reaches_the_flow_task_of_an_unnamed_frame(self):
        root = TemporaryDirectory(); self.addCleanup(root.cleanup)
        service = Service(Path(root.name))
        quotes = ['Анна вошла в дом.', 'На столе стояла чашка.']
        project = service.create_project({'title': 'Дом', 'story': ' '.join(quotes), 'mode': 'dynamic', 'style': 'ink illustration'})
        episode = {'character_ids': ['anna'], 'characters': ['Анна'], 'location': 'Дом'}
        with service.db.transaction() as db:
            db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?',
                       (dump({'diagnostics': {'storyboard': {'semantic_episodes': [episode]}}}), project['id']))
            (Path(root.name) / 'face.png').write_bytes(b'offline portrait')
            db.execute('''INSERT INTO characters(id,project_id,name,description,wardrobe,references_json,locked)
                          VALUES(?,?,?,?,?,?,?)''', ('anna', project['id'], 'Анна', 'Женщина', '{}', dump({'portrait': 'face'}), 1))
            casting = service.insert_generation(db, project['id'], 'casting', {}, character_id='anna', character_revision=1)
            db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)', ('face', project['id'], casting, 'face.png', 'face', 512, 512, 16))
            start = 0
            for position, quote in enumerate(quotes, 1):
                sid = uid(); named = position == 1
                db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)', (sid, project['id'], position))
                db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (sid, 1, dump({
                    'source_start': start, 'source_end': start + len(quote), 'source_quote': quote, 'beat': quote,
                    'characters': ['Анна'] if named else [], 'character_ids': ['anna'] if named else [], 'props': [], 'location': 'Дом',
                    'analysis_authority': 'deepseek-v2', 'population_policy': 'scene_participants' if named else 'source_unspecified',
                    'storyboard_frame': {'semantic_episode': 1, 'position': position, 'interpretation_status': 'source_bound_draft'}}), now()))
                start += len(quote) + 1
        for scene in service.project_prompts(project['id'])['scenes']:
            self.assertEqual([r['asset_id'] for r in scene['references']], ['face'])
        self.assertIn('is @Анна, the same person as in the attached reference', scene['flow_prompt'])


if __name__ == '__main__':
    unittest.main()
