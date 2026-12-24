import io
import json
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from PIL import Image, ImageDraw
from imagegen.db import uid, dump, now
from imagegen.domain import (DomainError, MAX_SCENES, validate_analysis, compile_prompt,
                             compile_flow_prompt, age_constraint, gender_constraint,
                             scene_has_explicit_unbound_person, scene_anonymous_people_count,
                             scene_over_shoulder_anonymous_people_count, normalize_prop_continuity)
from imagegen.service import SCENE_PROMPT_TEMPLATE_VERSION, Service
from tests.app_fixtures import analysis, panel_png, png, split_png
from imagegen.worker import Worker
from imagegen.server import Application, make_server
from imagegen.runtime import RuntimeManager
from imagegen.cast import CharacterEntityResolver


class AnalysisNormalizationTests(unittest.TestCase):

    def test_acoustic_label_never_creates_a_cast_card(self):
        story = 'Дэн услышал голос Майка в лесу. Майк был его старшим братом.'
        cast = CharacterEntityResolver(story).resolve([
            {'name': 'Голос Майка', 'description': 'Offscreen voice.', 'wardrobe': {}}
        ])
        names = [item['canonical_name'] for item in cast['characters']]
        self.assertNotIn('Голос Майка', names)


    def test_over_shoulder_employee_is_a_visible_second_person(self):
        scene = {'shot': 'Over-the-shoulder shot of Сотрудница центра looking toward Дэниел’s backpack.'}
        self.assertEqual(1, scene_over_shoulder_anonymous_people_count(scene, ['Дэниел']))

    def test_age_constraint_understands_exact_and_decade_ages(self):
        self.assertEqual({'minimum': 30, 'maximum': 39, 'label': '30–39 years old'},
                         age_constraint('A woman in her 30s.'))
        self.assertEqual({'minimum': 42, 'maximum': 42, 'label': '42 years old'},
                         age_constraint('Женщина 42 года, спокойная.'))
        self.assertEqual({'minimum': 8, 'maximum': 8, 'label': '8 years old'},
                         age_constraint('A girl, 8 years old.'))
        self.assertIsNone(age_constraint('Adult woman with dark hair.'))

    def test_age_constraint_understands_written_russian_age(self):
        self.assertEqual({'minimum': 25, 'maximum': 25, 'label': '25 years old'},
                         age_constraint('Молодой человек двадцати пяти лет, худощавый.'))

    def test_demographics_understand_roles_and_young_adult(self):
        self.assertEqual({'minimum': 25, 'maximum': 35, 'label': '25–35 years old'},
                         age_constraint('A young woman with dark hair.'))
        self.assertEqual({'value': 'male', 'label': 'man'}, gender_constraint('A quiet person', 'Her husband'))
        self.assertEqual({'value': 'female', 'label': 'woman'}, gender_constraint('A young woman', 'Daughter'))


    def test_portrait_for_a_thirty_something_forbids_unrequested_grey_hair(self):
        service = Service.__new__(Service)
        snapshot = service.casting_snapshot(
            {'mode': 'characters', 'style': 'realism'},
            {'name': 'Daughter', 'description': 'A woman in her 30s, wearing a business suit.'},
            profile={'unet': 'test'})
        self.assertIn('Do not show grey, silver, white or grey-streaked hair', snapshot['prompt'])

    def test_location_reference_is_readable_as_bank_or_living_room_without_text(self):
        service = Service.__new__(Service)
        project = {'style': 'realism'}
        bank = service.location_snapshot(project, {'name': 'Bank Vault', 'description': 'Secure bank room.'},
                                         profile={'unet': 'test'})
        room = service.location_snapshot(project, {'name': 'Living room', 'description': 'Family room at home.'},
                                         profile={'unet': 'test'})
        self.assertIn('service counter', bank['prompt'])
        self.assertIn('safe-deposit drawers', bank['prompt'])
        self.assertIn('sofa, armchair, coffee table', room['prompt'])
        self.assertIn('do not substitute an exterior facade',
                      ' COMPOSITION OVERRIDE: ' + room['location_anchor'] + ' Keep this exact type of interior; do not substitute an exterior facade.')

    def test_runtime_api_key_survives_application_restart(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            first = RuntimeManager(root).text_key
            second = RuntimeManager(root).text_key
            self.assertEqual(first, second)
            self.assertGreaterEqual(len(first), 32)


    def test_flow_prompt_keeps_worn_story_prop_and_adds_visual_detail(self):
        scene = {'beat': 'Anton discovers that the pot gives him strength.',
                 'source_quote': 'Антон надевает кастрюлю и чувствует прилив силы.',
                 'characters': ['Anton'], 'visible_people': 1,
                 'location_ref': 'Courtyard', 'time': 'Night', 'shot': 'Low-angle medium shot',
                 'emotion': 'astonished confidence',
                 'continuity_before': 'Anton lifts the pot from the ground.',
                 'continuity_after': 'He keeps the pot on his head.',
                 'props': [{'name': 'Magic pot', 'state': 'worn_on_head',
                            'holder': 'Anton', 'visible': True}]}
        prompt = compile_flow_prompt(
            {'style': 'cinematic photography'}, scene,
            characters=[{'name': 'Anton'}],
            locations=[{'name': 'Courtyard', 'description': 'Wet brick walls under a flickering lamp.'}],
            props=[{'name': 'Magic pot', 'description': 'Dented copper pot', 'importance': 'story'}])
        self.assertIn('Environment: Wet brick walls under a flickering lamp.', prompt)
        self.assertIn('Visual continuity:', prompt)
        self.assertIn('foreground, midground and background', prompt)
        self.assertIn('Keep referenced headwear exactly as specified', prompt)
        self.assertNotIn('bare head', prompt)
        self.assertNotIn('strictly no hat', prompt)

    def test_flow_prompt_allows_story_required_in_world_text_without_dialogue_overlays(self):
        scene = {'beat': 'Emma opens the letter.', 'source_quote': 'Emma reads a letter from her father.',
                 'characters': ['Emma'], 'visible_people': 1, 'location': 'Study',
                 'props': [{'name': 'Letter', 'state': 'held', 'holder': 'Emma', 'visible': True}]}
        prompt = compile_flow_prompt({'style': 'cinematic'}, scene,
                                     characters=[{'name': 'Emma'}], locations=[],
                                     props=[{'name': 'Letter', 'importance': 'story', 'description': 'Handwritten letter.'}])
        self.assertIn('In-world text is allowed only when the source explicitly calls for it', prompt)
        self.assertIn('physically printed, handwritten or engraved on that named object', prompt)
        self.assertIn('Never render words as floating, glowing or superimposed typography', prompt)
        self.assertIn('Never draw sound waves, voice trails', prompt)
        self.assertIn('Never add subtitles, captions, narration overlays, speech bubbles, dialogue balloons, dialogue windows', prompt)
        self.assertNotIn('No readable text anywhere', prompt)
        self.assertNotIn('show it closed, turned away, blank or too out of focus to read', prompt)

    def test_flow_prompt_requires_a_complete_recognisable_animal(self):
        scene = {'beat': 'The saola crosses the rainforest platform.',
                 'source_quote': 'Фотоловушка снимает саолу в тропическом лесу.',
                 'characters': ['Saola'], 'visible_people': 0,
                 'location': 'Rainforest platform', 'shot': 'Wide shot'}
        prompt = compile_flow_prompt(
            {'style': 'cinematic wildlife photography'}, scene,
            characters=[{'name': 'Saola', 'description': 'Entity type: animal; species: saola.'}])
        self.assertIn('head and eyes visible, full torso', prompt)
        self.assertIn('Never show only legs, hindquarters, torso, a cropped body fragment', prompt)
        self.assertIn('one intact continuous physically plausible form', prompt)

    def test_flow_prompt_never_hides_a_named_scene_character_as_remote_caller(self):
        scene = {'beat': 'The captain calls from the boat and Thomas answers him.',
                 'source_quote': 'Captain Reed calls Thomas from the boat.',
                 'characters': ['Thomas', 'Captain Reed'], 'visible_people': 2,
                 'location': 'Boat dock', 'shot': 'Two-shot'}
        prompt = compile_flow_prompt({'style': 'mystery illustration'}, scene,
                                     characters=[{'name': 'Thomas'}, {'name': 'Captain Reed'}])
        self.assertIn('Featuring @Thomas, @Captain Reed', prompt)
        self.assertNotIn('remote caller or speaker is heard only off-screen', prompt)
        self.assertIn('One single full-frame image only', prompt)

    def test_flow_prompt_requires_complete_body_for_wide_movement_shot(self):
        scene = {'beat': 'Thomas climbs the lighthouse stairs.',
                 'source_quote': 'Thomas walks onto the balcony.',
                 'characters': ['Thomas'], 'visible_people': 1,
                 'location': 'Lighthouse', 'shot': 'Wide shot'}
        prompt = compile_flow_prompt({'style': 'mystery illustration'}, scene,
                                     characters=[{'name': 'Thomas'}])
        self.assertIn('Full-body composition', prompt)
        self.assertIn('two complete legs and both feet', prompt)
        self.assertIn('building cross-section', prompt)

    def test_flow_prompt_never_requests_a_person_without_cast_or_explicit_role(self):
        scene = {'beat': 'His face shows fatigue.', 'source_quote': 'The documents lie on the desk.',
                 'characters': [], 'visible_people': 1, 'location': 'Study'}
        prompt = compile_flow_prompt({'style': 'cinematic'}, scene, characters=[], locations=[])
        self.assertIn('Uninhabited scene, empty setting, no people', prompt)
        self.assertNotIn('Solo shot, exactly 1 person', prompt)


    def test_explicit_one_off_role_remains_allowed_without_reference_cast(self):
        scene = {'source_quote': 'A guard opens the gate.',
                 'beat': 'A guard opens the gate.', 'characters': [], 'wardrobe': {}}
        self.assertTrue(scene_has_explicit_unbound_person(scene, ['Alexey']))

    def test_episodic_roles_keep_human_scene_contract_without_portrait_cards(self):
        scene = {
            'source_quote': 'Деревенский плотник вырезал рукояти, кожевник шил ножны.',
            'beat': 'Плотник и кожевник готовят детали в кузнице.',
            'characters': [], 'visible_people': 0, 'location': 'Кузница', 'shot': 'Medium two-shot',
        }
        self.assertEqual(2, scene_anonymous_people_count(scene, ['Мартин', 'Лука']))
        flow = compile_flow_prompt({'style': 'medieval illustration'},
                                   {**scene, 'visible_people': 2}, characters=[])
        self.assertNotIn('Uninhabited scene', flow)
        self.assertIn('Exactly 2 anonymous source-described participants', flow)

    def test_anonymous_group_role_uses_bounded_people_contract(self):
        scene = {
            'source_quote': 'К первому снегу солдаты приехали за оружием.',
            'beat': 'Солдаты заходят в кузницу.', 'characters': [], 'visible_people': 0,
        }
        self.assertEqual(3, scene_anonymous_people_count(scene, ['Мартин', 'Лука']))
        single = {'source_quote': 'A soldier waits at the gate.', 'beat': 'A soldier waits.'}
        self.assertEqual(1, scene_anonymous_people_count(single, []))

    def test_prop_cannot_appear_before_its_source_backed_first_appearance(self):
        scenes = []
        for index in range(1, 8):
            quote = 'She remembers the years in her home.'
            if index == 7:
                quote = 'She begins packing boxes for the move.'
            scenes.append({'source_quote': quote, 'beat': quote, 'characters': ['Emma'],
                           'visible_people': 1, 'location': 'Home', 'location_ref': 'Home',
                           'props': [{'name': 'Box', 'state': 'placed', 'visible': True}]})
        data = {'props': [{'name': 'Box', 'description': 'Plain moving box.', 'importance': 'story',
                           'first_appearance': 1, 'default_state': 'absent'}], 'scenes': scenes}
        result = normalize_prop_continuity(data)
        self.assertEqual([], result['scenes'][1]['props'])
        self.assertEqual('placed', result['scenes'][6]['props'][0]['state'])
        self.assertTrue(result['scenes'][6]['props'][0]['visible'])


    def test_validation_recovers_repeated_animal_subject_in_a_scene(self):
        story = 'Панголин ночью идёт по лесной тропе.'
        data = {
            'characters': [{'name': 'Панголин', 'description': 'Entity type: animal; scaled mammal.', 'wardrobe': {}}],
            'locations': [], 'props': [],
            'scenes': [{'beat': 'The pangolin walks along the forest trail.', 'source_quote': story,
                        'characters': ['панголин', 'Панголин', ' Панголин '], 'wardrobe': {},
                        'location': '', 'time': 'Night', 'shot': 'Wide', 'emotion': 'cautious',
                        'continuity_before': '', 'continuity_after': ''}]
        }
        self.assertIs(validate_analysis(data, story), data)
        self.assertEqual(['Панголин'], data['scenes'][0]['characters'])


    def test_validation_supports_storyboards_above_one_hundred_scenes(self):
        story = ' '.join(f'Event {index}.' for index in range(101))
        data = analysis(101, characters=False)
        self.assertEqual(MAX_SCENES, 2000)
        self.assertIs(validate_analysis(data, story), data)


class PromptSafetyTests(unittest.TestCase):

    def scene(self, **changes):
        data = {'beat': 'A quiet coast is shown at sunrise.', 'source_quote': 'A quiet coast is shown at sunrise.',
                'characters': [], 'wardrobe': {}, 'location': 'Rocky coast', 'time': 'Sunrise',
                'shot': 'Wide landscape', 'continuity_before': '', 'continuity_after': ''}
        data.update(changes)
        return data

    def test_comic_illustration_forbids_people_and_dialogue(self):
        project = {'style': 'Cinematic graphic novel comic art', 'world': 'Ancient coast', 'mode': 'illustration'}
        prompt, references = compile_prompt(project, self.scene(manual_prompt='Show the sea and lighthouse.'), [])
        self.assertEqual([], references)
        self.assertIn('UNINHABITED SCENE', prompt)
        self.assertIn('empty of inhabitants and observers', prompt)
        self.assertIn('no speech bubbles', prompt)
        self.assertIn('dialogue balloons', prompt)
        self.assertIn('readable words', prompt)
        self.assertIn('preserving the uninhabited composition', prompt)

    def test_empty_character_scene_forbids_undescribed_people_and_extra_limbs(self):
        project = {'style': 'Cinematic photorealism', 'world': 'Modern city', 'mode': 'characters'}
        prompt, references = compile_prompt(project, self.scene(), [])
        self.assertEqual([], references)
        self.assertIn('UNINHABITED SCENE', prompt)
        self.assertIn('empty of inhabitants and observers', prompt)
        self.assertNotIn('third arms', prompt)
        self.assertNotIn('human faces', prompt)

    def test_source_dialogue_is_never_sent_to_the_image_model(self):
        project = {'style': 'Cinematic photorealism', 'world': 'Modern house', 'mode': 'characters'}
        prompt, _ = compile_prompt(project, self.scene(
            source_quote='A message says: «Meet me at this address».\n— You promised to work late.',
            beat='The woman confronts her husband without showing written words.'), [])
        self.assertIn('VISUAL STORYTELLING ONLY', prompt)
        self.assertIn('SINGLE FULL-FRAME IMAGE ONLY', prompt)
        self.assertIn('split screen', prompt)
        self.assertIn('timestamps', prompt)
        self.assertNotIn('Meet me at this address', prompt)
        self.assertNotIn('You promised to work late', prompt)

    def test_prompt_keeps_non_dialogue_source_evidence_for_repaired_shots(self):
        project = {'style': 'Cinematic photorealism', 'world': 'Old house', 'mode': 'characters'}
        prompt, _ = compile_prompt(project, self.scene(
            source_quote='The woman opens a sealed envelope in her late husband\'s wardrobe.',
            beat='Visually depict this exact story event.'), [])
        self.assertIn('Story evidence for this image', prompt)
        self.assertIn('The woman opens a sealed envelope', prompt)

    def test_people_scene_gets_explicit_emotion_without_sad_default(self):
        project = {'style': 'Cinematic photorealism', 'world': 'Modern house', 'mode': 'characters'}
        subject = {'id': 'woman-1', 'name': 'Anna', 'description': 'Adult woman with short dark hair',
                   'locked': True, 'references_json': json.dumps({'portrait': 'asset-1'}),
                   'wardrobe': '{}', 'revision': 1}
        prompt, _ = compile_prompt(project, self.scene(characters=['Анна'], emotion='relieved and hopeful'), [subject])
        self.assertIn('Visible emotion: relieved and hopeful', prompt)
        self.assertIn('Do not default to sadness', prompt)

    def test_object_reference_is_not_described_as_a_person(self):
        project = {'style': 'Cinematic photorealism', 'world': 'Harbour', 'mode': 'objects'}
        subject = {'id': 'ship-1', 'name': 'Ferry', 'description': 'A red steel ferry with a white bridge',
                   'entity_type': 'object', 'locked': True, 'references_json': json.dumps({'portrait': 'asset-1'}),
                   'wardrobe': '{}', 'revision': 3}
        prompt, references = compile_prompt(project, self.scene(), [subject])
        self.assertEqual('portrait', references[0]['role'])
        self.assertIn("Preserve this object's defining form", prompt)
        self.assertIn('do not turn it into a living figure', prompt)
        self.assertIn('UNINHABITED SCENE', prompt)
        self.assertNotIn('same facial structure', prompt)
        for name in ('Ferry', 'Station building'):
            with self.subTest(name=name):
                location = {'id': 'location', 'name': name, 'description': 'Steel and glass',
                            'locked': True, 'references': {'environment': 'asset-1'}}
                flow = compile_flow_prompt(project, self.scene(), locations=[location])
                self.assertIn('Preserve the defining form, materials', flow)
                self.assertNotIn("Preserve this character's identity", flow)


class ServiceTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.service = Service(self.temp.name)
        self.service.save_settings({'unet': 'flux-2-klein-4b-Q4.gguf', 'clip': 'qwen3-4b.gguf', 'vae': 'flux2-klein-vae.safetensors'})
        self.project = self.service.create_project({'title': 'Test', 'story': ' '.join(f'Event {i}.' for i in range(20)),
                                                    'style': 'Painting', 'idea': 'Space'})

    def import_story(self, count=2, characters=True):
        return self.service.import_analysis(self.project['id'], analysis(count, characters), 1)

    def complete(self, generation_id):
        generation = self.service.db.one('SELECT * FROM generations WHERE id=?', (generation_id,))
        profile = json.loads(generation['snapshot'])['profile']
        worker = Worker(self.service)
        if generation['purpose'] == 'casting':
            worker._detected_face_count = lambda _image: 1
        worker.save_image(generation, png(profile['width'], profile['height']))
        return self.service.db.one('SELECT * FROM generations WHERE id=?', (generation_id,))

    def lock_characters(self, project):
        for character in project['characters']:
            ids = self.service.cast(character['id'], 1)['generation_ids']
            generation = self.complete(ids[0])
            self.service.lock(character['id'], {'portrait': generation['asset_id']}, character['revision'],
                              {'one_person': True, 'gender': True, 'age': True})

    def assert_saved_review(self, generation_id, field, flag=None):
        generation = self.service.db.one('SELECT * FROM generations WHERE id=?', (generation_id,))
        self.assertEqual('succeeded', generation['state'])
        asset = self.service.asset(generation['asset_id'])
        self.assertTrue((self.service.root / asset['path']).is_file())
        review = json.loads(generation['snapshot'])[field]
        self.assertEqual('needs_review', review['status'])
        if flag is not None:
            self.assertIn(flag, review['flags'])

    def test_analysis_rejects_invented_source(self):
        data = analysis()
        data['scenes'][0]['source_quote'] = 'This is not in story'
        with self.assertRaises(DomainError):
            self.service.import_analysis(self.project['id'], data, 1)
        self.assertEqual([], self.service.detail(self.project['id'])['scenes'])

    def test_analysis_rejects_unknown_cast_and_wardrobe(self):
        for field, value in [('characters', ['Stranger']), ('wardrobe', {'Ada': 'unknown'})]:
            data = analysis()
            data['scenes'][0][field] = value
            with self.assertRaises(DomainError):
                validate_analysis(data, self.project['story'])

    def test_casting_lock_required(self):
        project = self.import_story()
        with self.assertRaises(DomainError):
            self.service.batch(project['id'], 'first')
        self.lock_characters(project)
        batch = self.service.batch(project['id'], 'first')
        self.assertEqual(batch['state'], 'running')

    def test_foreign_identity_reference_rejected(self):
        project = self.import_story()
        a, b = project['characters']
        generation = self.complete(self.service.cast(a['id'], 1)['generation_ids'][0])
        with self.assertRaises(DomainError):
            self.service.lock(b['id'], {'portrait': generation['asset_id']}, 1,
                              {'one_person': True, 'gender': True, 'age': True})

    def test_human_portrait_locks_immediately_after_selection(self):
        project = self.import_story()
        character = project['characters'][0]
        generation = self.complete(self.service.cast(character['id'], 1)['generation_ids'][0])
        locked = self.service.lock(character['id'], {'portrait': generation['asset_id']}, character['revision'])
        self.assertTrue(locked['locked'])

    def test_locked_identity_is_immutable(self):
        project = self.import_story()
        self.lock_characters(project)
        with self.assertRaises(DomainError):
            self.service.edit_character(project['characters'][0]['id'], 'New face', 1)

    def test_recurring_location_is_cast_locked_and_bound_to_its_scene(self):
        data = analysis(1)
        data['locations'] = [{'name': 'Anna house exterior',
                              'description': 'Two-storey brick house, blue front door, three windows on the upper floor.'}]
        data['scenes'][0]['location_ref'] = 'Anna house exterior'
        project = self.service.import_analysis(self.project['id'], data, 1)
        location = project['locations'][0]
        generation_id = self.service.cast_location(location['id'], 1)['generation_ids'][0]
        generation = self.complete(generation_id)
        self.service.lock_location(location['id'], {'environment': generation['asset_id']}, location['revision'])
        self.lock_characters(project)
        snapshot = self.service.scene_snapshot(self.service.scene(project['scenes'][0]['id']))
        self.assertEqual('environment', snapshot['references'][0]['role'])
        self.assertIn('Keep the architectural footprint, facade, door and window positions', snapshot['prompt'])

    def test_narrative_location_reference_does_not_render_its_people(self):
        project = self.service.project(self.project['id'])
        project['world'] = 'A story about an elderly woman and a notary.'
        snapshot = self.service.location_snapshot(project, {'name': 'Notary Office',
            'description': "Where Anna meets with a notary to learn about her husband's wishes."})
        self.assertEqual(12, snapshot['template_version'])
        self.assertNotIn('elderly woman', snapshot['prompt'])
        self.assertNotIn('Where Anna meets', snapshot['prompt'])
        self.assertIn('Ignore the narrative event', snapshot['prompt'])
        living = self.service.location_snapshot(project, {'name': 'Living room',
            'description': 'A dim room where the woman reads a letter.'})
        self.assertNotIn('where the woman reads', living['prompt'])
        self.assertEqual(12, living['template_version'])

    def test_default_cast_creates_one_variant(self):
        project = self.import_story(1)
        result = self.service.cast(project['characters'][0]['id'])
        self.assertEqual(1, len(result['generation_ids']))
        snapshot = json.loads(self.service.db.one('SELECT snapshot FROM generations WHERE id=?',
                                                  (result['generation_ids'][0],))['snapshot'])
        self.assertEqual((768, 432), (snapshot['profile']['width'], snapshot['profile']['height']))
        self.assertIn('Exactly one person', snapshot['prompt'])

    def test_unprofiled_flow_reference_cast_defaults_to_two_variants(self):
        self.service.save_settings({'image_backend': 'flow'})
        project = self.service.create_project({'title': 'Objects', 'story': 'Event 0.',
                                               'mode': 'objects', 'style': 'Painting'})
        data = analysis(1, characters=False)
        data['locations'] = [{'name': 'Station', 'description': 'Stone station building'}]
        data['scenes'][0]['location_ref'] = 'Station'
        data['props'] = [{'name': 'Compass', 'description': 'Brass compass', 'importance': 'key',
                          'first_appearance': 1, 'default_state': 'present'}]
        data['scenes'][0]['props'] = [{'name': 'Compass', 'state': 'present', 'visible': True}]
        project = self.service.import_analysis(project['id'], data, 1)

        for kind, target, cast, lock, role in (
            ('location', project['locations'][0], self.service.cast_location, self.service.lock_location, 'environment'),
            ('prop', project['props'][0], self.service.cast_prop, self.service.lock_prop, 'prop'),
        ):
            with self.subTest(kind=kind):
                target_id, revision = target['id'], target['revision']
                with self.assertRaisesRegex(DomainError, 'ровно два варианта'):
                    cast(target_id, count=1)
                first = cast(target_id)['generation_ids']
                self.assertEqual(2, len(set(first)))
                self.assertEqual(first, cast(target_id)['generation_ids'])
                self.assertEqual(first, self.service.reference_cast(kind, target)['generation_ids'])

                first_asset = self.complete(first[0])['asset_id']
                with self.assertRaises(DomainError):
                    self.service.select_reference(kind, target_id, first_asset, revision)

                second_asset = self.complete(first[1])['asset_id']
                self.assertNotEqual(first_asset, second_asset)
                self.service.select_reference(kind, target_id, second_asset, revision)
                locked = lock(target_id, {role: second_asset}, revision)
                self.assertTrue(locked['locked'])
                self.assertEqual(second_asset, json.loads(locked['references_json'])[role])


    def test_casting_prompt_makes_explicit_age_non_negotiable(self):
        data = analysis(1)
        data['world'] = 'A story about a woman in her 70s and her adult daughter.'
        project = self.service.import_analysis(self.project['id'], data, 1)
        character = project['characters'][0]
        self.service.edit_character(character['id'], 'A woman in her 30s with dark hair.', character['revision'])
        changed = self.service.character(character['id'])
        snapshot = self.service.casting_snapshot(self.service.project(changed['project_id']), changed)
        self.assertEqual({'minimum': 30, 'maximum': 39, 'label': '30–39 years old'}, snapshot['age_constraint'])
        self.assertEqual({'value': 'female', 'label': 'woman'}, snapshot['gender_constraint'])
        self.assertIn('STRICT AGE REQUIREMENT', snapshot['prompt'])
        self.assertIn('STRICT GENDER REQUIREMENT', snapshot['prompt'])
        self.assertIn('older than 39', snapshot['prompt'])
        self.assertIn('AGE APPEARANCE GUARD', snapshot['prompt'])
        self.assertIn('person in their thirties', snapshot['prompt'])
        self.assertNotIn('woman in her 70s', snapshot['prompt'])

    def test_child_casting_uses_child_guard_not_thirties_guard(self):
        project = self.import_story(1)
        character = project['characters'][0]
        self.service.edit_character(character['id'], 'A girl, 8 years old, with dark hair.', character['revision'])
        changed = self.service.character(character['id'])
        snapshot = self.service.casting_snapshot(self.service.project(changed['project_id']), changed)
        self.assertEqual({'minimum': 8, 'maximum': 8, 'label': '8 years old'}, snapshot['age_constraint'])
        self.assertEqual({'value': 'female', 'label': 'girl'}, snapshot['gender_constraint'])
        self.assertIn('child or teenager matching the stated age range', snapshot['prompt'])
        self.assertIn('unmistakable girl', snapshot['prompt'])
        self.assertNotIn('person in their thirties', snapshot['prompt'])

    def test_completed_analysis_waits_for_explicit_reference_selection(self):
        project = self.service.project(self.project['id'])
        with self.service.db.transaction() as connection:
            generation_id = self.service.insert_generation(connection, project['id'], 'analysis',
                {'profile': self.service.profile(), 'project': project, 'target': 2})
        generation = self.service.db.one('SELECT * FROM generations WHERE id=?', (generation_id,))
        Worker(self.service)._save_analysis(generation, analysis(2), project['version'])
        detail = self.service.detail(project['id'])
        casts = [item for item in detail['generations'] if item['purpose'] == 'casting']
        self.assertEqual([], casts)
        event = self.service.db.one(
            "SELECT data FROM events WHERE project_id=? AND kind='analysis_saved' ORDER BY rowid DESC LIMIT 1",
            (project['id'],),
        )
        self.assertEqual(0, json.loads(event['data'])['auto_casts'])

    def test_stale_cast_cannot_be_locked(self):
        project = self.import_story()
        character = project['characters'][0]
        generation = self.complete(self.service.cast(character['id'], 1)['generation_ids'][0])
        self.service.edit_character(character['id'], 'Changed face', 1)
        with self.assertRaises(DomainError):
            self.service.lock(character['id'], {'portrait': generation['asset_id']}, 2,
                              {'one_person': True, 'gender': True, 'age': True})

    def test_twenty_scenes_no_characters_export_order_and_metadata(self):
        project = self.import_story(20, False)
        batch = self.service.batch(project['id'], 'all')
        generations = self.service.db.all('SELECT * FROM generations WHERE batch_id=? ORDER BY rowid', (batch['id'],))
        self.assertEqual(20, len(generations))
        for generation in reversed(generations):
            self.complete(generation['id'])
            self.service.select_generation(generation['id'])
        payload = self.service.export(project['id'])
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(list(range(1, 21)), [s['scene']['position'] for s in manifest['scenes']])
            with Image.open(io.BytesIO(archive.read('contact_sheet.png'))) as sheet:
                self.assertEqual((1280, 1050), sheet.size)
            for scene in manifest['scenes']:
                with Image.open(io.BytesIO(archive.read(scene['file']))) as im:
                    self.assertEqual((1024, 576), im.size)
                self.assertIn('metadata/' + scene['generation']['id'] + '.json', archive.namelist())
                with Image.open(io.BytesIO(archive.read(scene['thumbnail']))) as thumb:
                    self.assertEqual((320, 180), thumb.size)
        # The download route writes the same archive to disk instead of memory.
        self.assertEqual({'ok': True, 'scenes': 20}, self.service.export_check(project['id']))
        with tempfile.TemporaryFile() as target:
            self.assertIsNone(self.service.export(project['id'], target=target))
            target.seek(0)
            with zipfile.ZipFile(target) as streamed:
                self.assertIn('manifest.json', streamed.namelist())
                self.assertEqual(zipfile.ZIP_STORED, streamed.getinfo(manifest['scenes'][0]['file']).compress_type)

    def test_idempotency_and_changed_request_conflict(self):
        project = self.import_story(characters=False)
        first = self.service.batch(project['id'], 'same')
        second = self.service.batch(project['id'], 'same')
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(2, len(self.service.detail(project['id'])['generations']))
        # A click on one frame that already waits reuses its queue.
        self.assertEqual(first['id'], self.service.batch(project['id'], 'other', [project['scenes'][0]['id']])['id'])
        self.assertEqual(2, len(self.service.detail(project['id'])['generations']))
        # The same key must not cover changed frames.
        scene = self.service.scene(project['scenes'][0]['id'])
        self.service.edit_scene(scene['id'], {'beat': scene['data']['beat'] + ' Changed.'}, scene['current_revision'])
        with self.assertRaises(DomainError) as caught:
            self.service.batch(project['id'], 'same')
        self.assertEqual(409, caught.exception.status)

    def test_scene_edit_preserves_other_results_and_old_snapshot(self):
        project = self.import_story(characters=False)
        self.service.batch(project['id'], 'all')
        generations = self.service.detail(project['id'])['generations']
        for generation in generations:
            self.complete(generation['id'])
            self.service.select_generation(generation['id'])
        target = project['scenes'][0]
        completed = {g['id']: g['snapshot'] for g in self.service.detail(project['id'])['generations']}
        self.service.edit_scene(target['id'], {'manual_prompt': 'A new frame'}, 1)
        changed = self.service.detail(project['id'])
        self.assertTrue(changed['scenes'][0]['stale'])
        self.assertFalse(changed['scenes'][1]['stale'])
        self.assertEqual(generations[1]['id'], changed['scenes'][1]['active_generation_id'])
        historical = next(g for g in changed['generations'] if g['id'] == generations[0]['id'])
        self.assertEqual(completed[generations[0]['id']], historical['snapshot'])
        with self.assertRaises(DomainError):
            self.service.select_generation(generations[0]['id'])
        with self.assertRaises(DomainError):
            self.service.export(project['id'])
        batch = self.service.batch(project['id'], 'single', [target['id']])
        new = self.service.db.all('SELECT * FROM generations WHERE batch_id=?', (batch['id'],))
        self.assertEqual(1, len(new))
        self.assertIn('A new frame', json.loads(new[0]['snapshot'])['prompt'])

    def test_scene_revision_conflict(self):
        project = self.import_story(characters=False)
        scene = project['scenes'][0]
        self.service.edit_scene(scene['id'], {'manual_prompt': 'Updated'}, 1)
        with self.assertRaises(DomainError):
            self.service.edit_scene(scene['id'], {'manual_prompt': 'Lost update'}, 1)

    def test_cancel_queued_jobs_and_pause(self):
        project = self.import_story(characters=False)
        batch = self.service.batch(project['id'], 'all')
        self.service.control_batch(batch['id'], 'pause')
        Worker(self.service).tick()
        self.assertTrue(all(g['state'] == 'queued' for g in self.service.detail(project['id'])['generations']))
        self.service.control_batch(batch['id'], 'cancel')
        self.assertTrue(all(g['state'] == 'cancelled' for g in self.service.detail(project['id'])['generations']))

    def test_resume_refreshes_only_legacy_queued_scene_snapshots(self):
        project = self.import_story(count=3, characters=False)
        scene = self.service.scene(project['scenes'][0]['id'])
        scene['data']['source_quote'] = 'A woman enters the room.'
        with self.service.db.transaction() as connection:
            connection.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)',
                               (scene['id'], 2, dump(scene['data']), now()))
            connection.execute('UPDATE scenes SET current_revision=? WHERE id=?', (2, scene['id']))
        batch = self.service.batch(project['id'], 'legacy-resume')
        generations = {g['scene_id']: g for g in self.service.db.all(
            'SELECT * FROM generations WHERE batch_id=?', (batch['id'],))}
        generation = generations[scene['id']]
        current, finished = [generations[item['id']] for item in project['scenes'][1:]]
        legacy = json.loads(generation['snapshot'])
        legacy['template_version'] = SCENE_PROMPT_TEMPLATE_VERSION - 1
        legacy['uninhabited'] = True
        with self.service.db.transaction() as connection:
            connection.execute('UPDATE generations SET snapshot=? WHERE id=?', (dump(legacy), generation['id']))
            connection.execute("UPDATE generations SET state='succeeded', snapshot=? WHERE id=?",
                               (dump(legacy), finished['id']))
        self.service.control_batch(batch['id'], 'pause')
        self.service.control_batch(batch['id'], 'resume')
        resumed = self.service.db.one('SELECT snapshot FROM generations WHERE id=?', (generation['id'],))
        snapshot = json.loads(resumed['snapshot'])
        self.assertEqual(SCENE_PROMPT_TEMPLATE_VERSION, snapshot['template_version'])
        self.assertFalse(snapshot['uninhabited'])
        current_after = self.service.db.one('SELECT snapshot FROM generations WHERE id=?', (current['id'],))
        finished_after = self.service.db.one('SELECT snapshot FROM generations WHERE id=?', (finished['id'],))
        self.assertEqual(current['snapshot'], current_after['snapshot'])
        self.assertEqual(legacy, json.loads(finished_after['snapshot']))


    def test_unexpected_shutdown_pauses_queue_and_never_retries_active_frame(self):
        project = self.import_story(characters=False)
        batch = self.service.batch(project['id'], 'interrupted')
        generation = self.service.db.one('SELECT * FROM generations WHERE scene_id=?', (project['scenes'][0]['id'],))
        Worker(self.service).update(generation, state='running', progress={'stage': 'Генерация', 'percent': 54})
        Worker(self.service).recover_after_unexpected_shutdown()
        recovered = self.service.detail(project['id'])['generations'][0]
        self.assertEqual('resource_degraded', recovered['state'])
        self.assertIn('неожиданным выключением', recovered['error'])
        self.assertEqual('Прервано аварийным выключением', recovered['progress']['stage'])
        self.assertEqual('paused', self.service.db.one('SELECT state FROM batches WHERE id=?', (batch['id'],))['state'])

    @patch('imagegen.worker.PEOPLE_COUNT_CHECKS', True)  # YOLO counting is off in the product
    def test_uninhabited_scene_with_detected_face_is_saved_for_review(self):
        project = self.import_story(characters=False)
        self.service.batch(project['id'], 'face-check', [project['scenes'][0]['id']])
        generation = self.service.db.one('SELECT * FROM generations WHERE scene_id=?', (project['scenes'][0]['id'],))
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 1
        worker._detected_person_count = lambda _image: 0
        worker._detected_hand_count = lambda _image: 0
        worker.save_image(generation, png())
        self.assert_saved_review(generation['id'], 'composition_review', 'possible_extra_people')

    @patch('imagegen.worker.PEOPLE_COUNT_CHECKS', True)  # YOLO counting is off in the product
    def test_casting_reference_rejects_extra_people(self):
        project = self.import_story(1)
        generation_id = self.service.cast(project['characters'][0]['id'], 1)['generation_ids'][0]
        generation = self.service.db.one('SELECT * FROM generations WHERE id=?', (generation_id,))
        profile = json.loads(generation['snapshot'])['profile']
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 2
        with self.assertRaisesRegex(DomainError, 'ровно одно лицо'):
            worker.save_image(generation, png(profile['width'], profile['height']))
        self.assertEqual([], self.service.db.all('SELECT * FROM assets'))

    @patch('imagegen.worker.PEOPLE_COUNT_CHECKS', True)  # YOLO counting is off in the product
    def test_extra_whole_person_is_saved_for_review_even_when_faces_are_hidden(self):
        project = self.import_story(1)
        self.lock_characters(project)
        batch = self.service.batch(project['id'], 'extra-silhouette', [project['scenes'][0]['id']])
        generation = self.service.db.one('SELECT * FROM generations WHERE batch_id=?', (batch['id'],))
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 1
        worker._detected_person_count = lambda _image: 3
        worker._detected_hand_count = lambda _image: 0
        worker.save_image(generation, png())
        self.assert_saved_review(generation['id'], 'composition_review', 'possible_extra_people')

    def test_visible_people_contract_includes_anonymous_source_character(self):
        project = self.import_story(1)
        self.lock_characters(project)
        scene = self.service.scene(project['scenes'][0]['id'])
        scene['data'].update({'characters': ['Ada'], 'character_ids': [project['characters'][0]['id']],
                              'visible_people': 2,
                              'source_quote': 'Ada speaks with a stranger.', 'beat': 'Ada speaks with a stranger.'})
        with self.service.db.transaction() as connection:
            connection.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)',
                               (scene['id'], 2, dump(scene['data']), now()))
            connection.execute('UPDATE scenes SET current_revision=? WHERE id=?', (2, scene['id']))
        snapshot = self.service.scene_snapshot(self.service.scene(scene['id']))
        self.assertEqual(2, snapshot['expected_people'])
        self.assertIn('Exactly 2 visible human subject(s) total', snapshot['prompt'])
        self.assertIn('exactly 1 anonymous supporting person(s)', snapshot['prompt'])
        flow = compile_flow_prompt(project, snapshot['scene'], characters=[project['characters'][0]])
        self.assertIn('Exactly 2 people total', flow)
        self.assertIn('exactly 1 anonymous source-described participant(s)', flow)
        unspecified = {**snapshot['scene'], 'population_count_basis': 'named_identity_registry'}
        flow = compile_flow_prompt(project, unspecified, characters=[project['characters'][0]])
        self.assertNotIn('exactly 1 anonymous source-described participant(s)', flow)

    def test_unlinked_human_scene_is_not_mistaken_for_an_empty_scene(self):
        project = self.import_story(characters=False)
        scene = self.service.scene(project['scenes'][0]['id'])
        scene['data']['source_quote'] = 'A woman walks into the room.'
        with self.service.db.transaction() as connection:
            connection.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)',
                               (scene['id'], 2, dump(scene['data']), now()))
            connection.execute('UPDATE scenes SET current_revision=? WHERE id=?', (2, scene['id']))
        snapshot = self.service.scene_snapshot(self.service.scene(scene['id']))
        self.assertFalse(snapshot['uninhabited'])
        self.assertEqual(1, snapshot['expected_people'])
        self.assertNotIn('UNINHABITED SCENE', snapshot['prompt'])
        self.assertIn('no fixed identity reference is available', snapshot['prompt'])
        self.service.batch(project['id'], 'human-not-empty', [scene['id']])
        generation = self.service.db.one('SELECT * FROM generations WHERE scene_id=?', (scene['id'],))
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 1
        worker._detected_person_count = lambda _image: 0
        worker._detected_hand_count = lambda _image: 0
        worker.save_image(generation, png())
        self.assertEqual('succeeded', self.service.db.one('SELECT state FROM generations WHERE id=?', (generation['id'],))['state'])

    def test_contact_sheet_grid_is_saved_as_story_frame(self):
        project = self.import_story(characters=False)
        scene_id = project['scenes'][0]['id']
        self.service.batch(project['id'], 'panel-check', [scene_id])
        generation = self.service.db.one('SELECT * FROM generations WHERE scene_id=?', (scene_id,))
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 0
        worker._detected_person_count = lambda _image: 0
        worker._detected_hand_count = lambda _image: 0
        worker.save_image(generation, panel_png())
        saved = self.service.db.one('SELECT state, asset_id FROM generations WHERE id=?', (generation['id'],))
        self.assertEqual('succeeded', saved['state'])
        asset = self.service.db.one('SELECT path FROM assets WHERE id=?', (saved['asset_id'],))
        self.assertTrue((self.service.root / asset['path']).is_file())

    def test_flow_upload_accepts_matching_character_face(self):
        project = self.import_story(1)
        self.lock_characters(project)
        scene_id = project['scenes'][0]['id']
        assets_before = len(self.service.db.all('SELECT * FROM assets WHERE project_id=?', (project['id'],)))
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 1
        worker._detected_person_count = lambda _image: 1
        worker._detected_hand_count = lambda _image: 0
        worker._identity_similarity = lambda _image, _ref: 0.85
        worker._identity_assignment_similarity = lambda _image, _refs: 0.85
        worker._identity_face_too_small = lambda _image, _exp=1: False
        candidate = io.BytesIO()
        Image.new('RGB', (1024, 576), '#31597a').save(candidate, format='PNG')
        self.service.upload_scene_image(
            scene_id, candidate.getvalue(), image_validator=worker.validate_external_scene_image
        )
        self.assertEqual(assets_before + 1, len(self.service.db.all('SELECT * FROM assets WHERE project_id=?', (project['id'],))))

    def test_flow_upload_saves_mismatched_face_for_review(self):
        project = self.import_story(1)
        self.lock_characters(project)
        scene_id = project['scenes'][0]['id']
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 1
        worker._detected_person_count = lambda _image: 1
        worker._detected_hand_count = lambda _image: 0
        worker._identity_similarity = lambda _image, _ref: 0.12
        worker._identity_assignment_similarity = lambda _image, _refs: 0.12
        worker._identity_face_too_small = lambda _image, _exp=1: False
        candidate = io.BytesIO()
        Image.new('RGB', (1024, 576), '#31597a').save(candidate, format='PNG')
        result = self.service.upload_scene_image(
            scene_id, candidate.getvalue(), image_validator=worker.validate_external_scene_image
        )
        self.assert_saved_review(result['generation_id'], 'identity_review')

    def test_flow_upload_saves_a_two_panel_image(self):
        project = self.import_story(characters=False)
        scene_id = project['scenes'][0]['id']
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 0
        worker._detected_person_count = lambda _image: 0
        worker._detected_hand_count = lambda _image: 0
        result = self.service.upload_scene_image(
            scene_id, split_png(), image_validator=worker.validate_external_scene_image
        )
        asset = self.service.db.one('SELECT path FROM assets WHERE id=?', (result['asset_id'],))
        self.assertTrue((self.service.root / asset['path']).is_file())

    def test_dark_frame_edges_are_not_mistaken_for_panel_dividers(self):
        image = Image.new('RGB', (1024, 576), '#526880')
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 150, 575), fill='#101010')
        draw.rectangle((870, 0, 1023, 575), fill='#101010')
        self.assertFalse(Worker._has_panel_grid(image))

    def test_narrow_natural_shadow_does_not_count_as_a_panel_gutter(self):
        image = Image.new('RGB', (1024, 576), '#526880')
        draw = ImageDraw.Draw(image)
        # A dark trunk/shadow can extend through a shot, but the scenery on
        # both sides remains continuous. It is not a contact-sheet separator.
        draw.rectangle((509, 0, 514, 575), fill='#101010')
        self.assertFalse(Worker._has_panel_grid(image))

    def test_broad_natural_horizon_does_not_count_as_a_panel_gutter(self):
        image = Image.new('RGB', (1024, 576), '#526880')
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 260, 1023, 340), fill='#101010')
        self.assertFalse(Worker._has_panel_grid(image))

    @patch('imagegen.worker.PEOPLE_COUNT_CHECKS', True)  # YOLO counting is off in the product
    def test_extra_visible_faces_or_hands_are_saved_for_review(self):
        project = self.import_story(1)
        self.lock_characters(project)
        self.service.batch(project['id'], 'anatomy-check', [project['scenes'][0]['id']])
        generation = self.service.db.one('SELECT * FROM generations WHERE scene_id=?', (project['scenes'][0]['id'],))
        worker = Worker(self.service, runtime=object())
        worker._detected_face_count = lambda _image: 3
        worker._detected_person_count = lambda _image: 0
        worker._detected_hand_count = lambda _image: 5
        worker.save_image(generation, png())
        self.assert_saved_review(generation['id'], 'composition_review', 'possible_extra_people')
        self.assert_saved_review(generation['id'], 'composition_review', 'possible_extra_hands')

    def test_bad_image_dimensions_do_not_succeed(self):
        project = self.import_story(characters=False)
        self.service.batch(project['id'], 'all')
        generation = self.service.db.one('SELECT * FROM generations LIMIT 1')
        with self.assertRaises(DomainError):
            Worker(self.service).save_image(generation, png(512,512))
        self.assertEqual([], self.service.db.all('SELECT * FROM assets'))

    def test_cancel_race_does_not_select_image(self):
        project = self.import_story(characters=False)
        self.service.batch(project['id'], 'all')
        generation = self.service.db.one('SELECT * FROM generations LIMIT 1')
        self.service.cancel_generation(generation['id'])
        saved = self.complete(generation['id'])
        self.assertEqual('cancelled', saved['state'])
        self.assertIsNone(self.service.scene(generation['scene_id'])['active_generation_id'])

    def test_unknown_scene_and_non_loopback_settings_rejected(self):
        self.import_story(characters=False)
        with self.assertRaises(DomainError):
            self.service.batch(self.project['id'], 'bad', ['foreign-scene'])
        with self.assertRaises(DomainError):
            self.service.save_settings({'comfy_url': 'http://remote.example:8188'})

    def test_scene_clothing_uses_portrait_identity_without_clothing_reference(self):
        data = analysis(1)
        data['characters'][0]['wardrobe'] = {'space': 'White spacesuit'}
        data['scenes'][0]['wardrobe'] = {'Ada': 'space'}
        project = self.service.import_analysis(self.project['id'], data, 1)
        ada, ben = project['characters']
        portrait = self.complete(self.service.cast(ada['id'], 1)['generation_ids'][0])
        self.service.lock(ada['id'], {'portrait': portrait['asset_id']}, 1,
                          {'one_person': True, 'gender': True, 'age': True})
        ben_image = self.complete(self.service.cast(ben['id'], 1)['generation_ids'][0])
        self.service.lock(ben['id'], {'portrait': ben_image['asset_id']}, 1,
                          {'one_person': True, 'gender': True, 'age': True})
        snapshot = self.service.scene_snapshot(self.service.scene(project['scenes'][0]['id']))
        self.assertEqual(portrait['asset_id'], snapshot['references'][0]['asset_id'])
        self.assertEqual('portrait', snapshot['references'][0]['role'])
        self.assertIn('White spacesuit', snapshot['prompt'])
        self.assertIn('SINGLE FULL-FRAME IMAGE ONLY', snapshot['prompt'])
        self.assertIn('Visible emotion:', snapshot['prompt'])
        self.assertIn('no duplicate body parts', snapshot['prompt'])
        self.assertFalse(snapshot['detail_faces'])

    def test_separate_clothing_reference_generation_is_rejected(self):
        project = self.import_story(1)
        character = project['characters'][0]
        portrait = self.complete(self.service.cast(character['id'], 1)['generation_ids'][0])
        with self.assertRaises(DomainError):
            self.service.cast(character['id'], 1, portrait['asset_id'], 'unused')


class HttpTests(unittest.TestCase):
    @classmethod

    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.app = Application(cls.temp.name)
        cls.server = make_server(cls.app, 0)
        cls.thread = threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.base = 'http://127.0.0.1:' + str(cls.server.server_port)

    @classmethod

    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self,path,data=None,headers=None):
        request=urllib.request.Request(self.base+path,data=json.dumps(data).encode() if data is not None else None,
            headers=headers or {})
        try:
            with urllib.request.urlopen(request,timeout=5) as response:
                return response.status,response.read()
        except urllib.error.HTTPError as error:
            return error.code,error.read()

    def test_static_and_session(self):
        status,body=self.request('/')
        self.assertEqual(200,status)
        self.assertIn(b'<title>Mirage</title>',body)
        for path in ('/app.js', '/ui-config.mjs', '/presets/realism.png'):
            self.assertEqual(200, self.request(path)[0])
        status,body=self.request('/api/session')
        self.assertEqual(self.app.token,json.loads(body)['token'])

    def test_csrf_and_host_rejected(self):
        self.assertEqual(403,self.request('/api/projects',{})[0])
        self.assertEqual(403,self.request('/api/session',headers={'Host':'evil.example'})[0])
        self.assertEqual(403,self.request('/api/session',headers={'Origin':'http://evil.example'})[0])
        # A look-alike name or a sandboxed page must not obtain the session token.
        for headers in ({'Origin':'null'},{'Origin':'https://flow.google.com.evil.example'},{'Host':'localhost.evil.example:8765'},{'Host':'127.0.0.1.evil.example'}):
            self.assertEqual(403,self.request('/api/session',headers=headers)[0],headers)
        for headers in ({'Origin':'https://flow.google.com'},{'Origin':'chrome-extension://abc'},{'Host':'localhost'}):
            self.assertEqual(200,self.request('/api/session',headers=headers)[0],headers)

    def test_create_and_read_roundtrip(self):
        status,body=self.request('/api/projects',{'title':'HTTP','story':'Real story.','style':'paint','mode':'dynamic'},
            {'X-Session-Token':self.app.token})
        self.assertEqual(200,status,body)
        project=json.loads(body)
        self.assertEqual('dynamic',project['mode'])
        self.assertEqual(200,self.request('/api/projects/'+project['id'])[0])

    def test_analysis_api_accepts_large_video_storyboard_target(self):
        status, body = self.request('/api/projects', {'title': 'Long video', 'story': 'Story.',
            'style': 'paint', 'mode': 'illustration'}, {'X-Session-Token': self.app.token})
        self.assertEqual(200, status, body)
        project = json.loads(body)
        status, body = self.request('/api/projects/' + project['id'] + '/analyse',
            {'target': MAX_SCENES}, {'X-Session-Token': self.app.token})
        self.assertEqual(200, status, body)
        generation_id = json.loads(body)['generation_id']
        snapshot = json.loads(self.app.service.db.one(
            'SELECT snapshot FROM generations WHERE id=?', (generation_id,))['snapshot'])
        self.assertEqual(MAX_SCENES, snapshot['target'])

    def test_unknown_project_mode_is_rejected(self):
        status,_=self.request('/api/projects',{'title':'HTTP','story':'Real story.',
            'style':'paint','mode':'unknown'}, {'X-Session-Token':self.app.token})
        self.assertEqual(400,status)

    def test_missing_and_traversal(self):
        self.assertEqual(404,self.request('/../pyproject.toml')[0])
        self.assertEqual(404,self.request('/api/assets/unknown')[0])


class GoogleFlowIntegrationTests(unittest.TestCase):

    def test_flow_proxy_generation_waits_for_bridge_and_is_completed_by_upload(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            service = Service(temp_dir)
            service.save_settings({'image_backend': 'flow', 'unet': 'u', 'clip': 'c', 'vae': 'v'})
            project = service.create_project({'title': 'Flow story', 'story': ' '.join(f'Event {i}.' for i in range(5)), 'style': 'realism'})
            service.import_analysis(project['id'], analysis(1, characters=False), 1)
            scene = service.detail(project['id'])['scenes'][0]
            batch = service.batch(project['id'], 'flow-regenerate', [scene['id']])
            proxy = service.db.one('SELECT * FROM generations WHERE batch_id=?', (batch['id'],))
            repeated = service.batch(project['id'], 'flow-regenerate-again', [scene['id']])
            self.assertEqual(batch['id'], repeated['id'])

            # The local worker must not claim or cancel browser-owned Flow work.
            Worker(service).tick()
            self.assertEqual('queued', service.db.one('SELECT state FROM generations WHERE id=?', (proxy['id'],))['state'])
            prompts = service.project_prompts(project['id'])
            self.assertFalse(prompts['scenes'][0]['has_image'])

            uploaded = service.upload_scene_image(scene['id'], png())
            self.assertEqual(proxy['id'], uploaded['generation_id'])
            completed = service.db.one('SELECT * FROM generations WHERE id=?', (proxy['id'],))
            self.assertEqual('succeeded', completed['state'])
            self.assertIsNotNone(completed['asset_id'])
            self.assertTrue(service.project_prompts(project['id'])['scenes'][0]['has_image'])

            Worker(service).tick()
            self.assertEqual('completed', service.db.one('SELECT state FROM batches WHERE id=?', (batch['id'],))['state'])

    def test_flow_upload_completes_duplicate_and_paused_proxy_without_sticking(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            service = Service(temp_dir)
            service.save_settings({'image_backend': 'flow', 'unet': 'u', 'clip': 'c', 'vae': 'v'})
            project = service.create_project({'title': 'Flow story', 'story': ' '.join(f'Event {i}.' for i in range(5)), 'style': 'realism'})
            service.import_analysis(project['id'], analysis(1, characters=False), 1)
            scene_id = service.detail(project['id'])['scenes'][0]['id']
            paused_batch = service.batch(project['id'], 'paused-flow', [scene_id])
            service.control_batch(paused_batch['id'], 'pause')
            # A paused attempt must not suppress a new requested regeneration.
            active_batch = service.batch(project['id'], 'active-flow', [scene_id])
            self.assertNotEqual(paused_batch['id'], active_batch['id'])
            self.assertFalse(service.project_prompts(project['id'])['scenes'][0]['has_image'])
            service.upload_scene_image(scene_id, png())
            for batch in (paused_batch, active_batch):
                proxy = service.db.one('SELECT state FROM generations WHERE batch_id=?', (batch['id'],))
                self.assertEqual('succeeded', proxy['state'])
            Worker(service).refresh_batches()
            for batch in (paused_batch, active_batch):
                self.assertEqual('completed', service.db.one('SELECT state FROM batches WHERE id=?', (batch['id'],))['state'])

    def test_upload_scene_image_updates_active_generation_and_creates_asset(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            service = Service(temp_dir)
            service.save_settings({'unet': 'u', 'clip': 'c', 'vae': 'v'})
            project = service.create_project({'title': 'Story', 'story': ' '.join(f'Event {i}.' for i in range(5)), 'style': 'realism'})
            service.import_analysis(project['id'], analysis(2), 1)
            scenes = service.detail(project['id'])['scenes']
            scene = scenes[0]

            image_bytes = png(800, 450)
            res = service.upload_scene_image(scene['id'], image_bytes)
            self.assertEqual(scene['id'], res['scene_id'])

            detail = service.detail(project['id'])
            updated_scene = detail['scenes'][0]
            self.assertEqual(res['generation_id'], updated_scene['active_generation_id'])
            self.assertFalse(updated_scene['stale'])

            asset = service.asset(res['asset_id'])
            self.assertEqual(1024, asset['width'])
            self.assertEqual(576, asset['height'])
            self.assertTrue((service.root / asset['path']).exists())

    def test_upload_character_and_location_locks_references(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            service = Service(temp_dir)
            service.save_settings({'unet': 'u', 'clip': 'c', 'vae': 'v'})
            project = service.create_project({'title': 'Story', 'story': 'Ada and Ben in Room. Event 0.', 'style': 'realism'})
            data = analysis(1, characters=True)
            data['locations'] = [{'name': 'Room', 'description': 'Cosy room.'}]
            service.import_analysis(project['id'], data, 1)

            detail = service.detail(project['id'])
            char = detail['characters'][0]
            loc = detail['locations'][0]

            char_img = png(512, 512)
            char_res = service.upload_character_portrait(char['id'], char_img)
            self.assertTrue(char_res['locked'])
            self.assertIn('portrait', json.loads(char_res['references_json']))

            loc_img = png(768, 432)
            loc_res = service.upload_location_image(loc['id'], loc_img)
            self.assertTrue(loc_res['locked'])
            self.assertIn('environment', json.loads(loc_res['references_json']))

    def test_project_prompts_and_server_dispatch_upload(self):
        import base64
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            app.service.save_settings({'unet': 'u', 'clip': 'c', 'vae': 'v'})
            project = app.service.create_project({'title': 'Story', 'story': ' '.join(f'Event {i}.' for i in range(5)), 'style': 'realism'})
            app.service.import_analysis(project['id'], analysis(2), 1)

            # Test project_prompts
            prompts = app.dispatch('GET', f'/api/projects/{project["id"]}/prompts', {})
            self.assertEqual(project['id'], prompts['project_id'])
            self.assertEqual(2, len(prompts['scenes']))
            self.assertIn('prompt', prompts['scenes'][0])
            self.assertIn('flow_prompt', prompts['scenes'][0])
            self.assertIn('references', prompts['scenes'][0])
            self.assertIn('locked_characters', prompts)
            self.assertIn('locked_locations', prompts)
            self.assertIn('known_hashes', prompts)

            # Test telemetry endpoint
            telem_res = app.dispatch('POST', '/api/telemetry', {'event': 'test_ping', 'info': 'ok'})
            self.assertEqual('ok', telem_res['status'])

            # Test server upload endpoint
            scene_id = prompts['scenes'][0]['scene_id']
            b64_str = base64.b64encode(png(1024, 576)).decode('utf-8')
            upload_res = app.dispatch('POST', f'/api/scenes/{scene_id}/upload', {'image': f'data:image/png;base64,{b64_str}'})
            self.assertEqual(scene_id, upload_res['scene_id'])

            detail = app.service.detail(project['id'])
            self.assertEqual(upload_res['generation_id'], detail['scenes'][0]['active_generation_id'])

            # Test deduplication rejection on second scene
            scene2_id = prompts['scenes'][1]['scene_id']
            with self.assertRaises(DomainError) as ctx:
                app.dispatch('POST', f'/api/scenes/{scene2_id}/upload', {'image': f'data:image/png;base64,{b64_str}'})
            self.assertEqual(409, ctx.exception.status)
            self.assertIn('дублирует', str(ctx.exception))

    def test_upload_scene_image_rejects_duplicate_of_location_reference(self):
        import base64
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            app.service.save_settings({'unet': 'u', 'clip': 'c', 'vae': 'v'})
            project = app.service.create_project({'title': 'Story', 'story': 'Ada in Room. Event 0.', 'style': 'realism'})
            data = analysis(1, characters=True)
            data['locations'] = [{'name': 'Room', 'description': 'Cosy room.'}]
            app.service.import_analysis(project['id'], data, 1)

            # Upload location reference
            locations = app.service.detail(project['id'])['locations']
            loc_id = locations[0]['id']
            loc_img_bytes = png(768, 432)
            loc_b64 = base64.b64encode(loc_img_bytes).decode('utf-8')
            app.dispatch('POST', f'/api/locations/{loc_id}/upload', {'image': f'data:image/png;base64,{loc_b64}'})

            # Attempt to upload the same location image as a scene image
            scene_id = app.service.detail(project['id'])['scenes'][0]['id']
            with self.assertRaises(DomainError) as ctx:
                app.dispatch('POST', f'/api/scenes/{scene_id}/upload', {'image': f'data:image/png;base64,{loc_b64}'})
            self.assertEqual(409, ctx.exception.status)
            self.assertIn('Room', str(ctx.exception))


    def test_exported_video_is_named_after_the_project(self):
        from imagegen.server import download_disposition
        header = download_disposition({'title': 'Тайна: города/руины?'})
        self.assertIn("filename*=UTF-8''%D0%A2%D0%B0%D0%B9%D0%BD%D0%B0%20", header)
        self.assertTrue(header.endswith('.mp4'))
        self.assertIn('filename="frameforge.mp4"', download_disposition({'title': '  '}))

    def test_waiting_queue_does_not_block_an_update(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            seen = []
            app.service.db.one = lambda sql, *args: seen.append(sql) or (
                {'id': 'g'} if 'generations' in sql and "'queued'" in sql else None)
            self.assertIsNone(app.update_busy())
            self.assertTrue(any('generations' in sql for sql in seen))

    def test_flow_pacing_settings_reach_the_bridge(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            hello = {'project_id': 'p', 'flow_project_id': 'f', 'adapter_connected': True,
                     'adapter_instance_id': 'tab', 'claim_adapter': True, 'running': False, 'status': 'ready'}
            first = app.dispatch('POST', '/api/bridge/v1/heartbeat', hello)
            self.assertEqual((12, 0), (first['image_concurrency_limit'], first['batch_pause_seconds']))
            self.assertEqual((first['long_pause_every'], first['long_pause_seconds']), (0, 0))
            app.dispatch('POST', '/api/settings', {'flow_image_concurrency': 4, 'flow_batch_pause_seconds': 60,
                                                   'flow_long_pause_every': 100, 'flow_long_pause_seconds': 180})
            long = app.dispatch('POST', '/api/bridge/v1/heartbeat', hello)
            self.assertEqual((long['long_pause_every'], long['long_pause_seconds']), (100, 180))
            for bad in ({'flow_long_pause_every': -1}, {'flow_long_pause_every': 5001},
                        {'flow_long_pause_seconds': 7201}, {'flow_long_pause_seconds': 2.5}):
                with self.assertRaises(DomainError):
                    app.dispatch('POST', '/api/settings', bad)
            paced = app.dispatch('POST', '/api/bridge/v1/heartbeat', hello)
            self.assertEqual((4, 60), (paced['image_concurrency_limit'], paced['batch_pause_seconds']))
            for bad in ({'flow_image_concurrency': 0}, {'flow_image_concurrency': 13},
                        {'flow_image_concurrency': True}, {'flow_batch_pause_seconds': -1},
                        {'flow_batch_pause_seconds': 4000}, {'flow_batch_pause_seconds': 1.5}):
                with self.assertRaises(DomainError):
                    app.dispatch('POST', '/api/settings', bad)

    def test_bridge_status_reports_the_served_userscript_version(self):
        from imagegen.server import STATIC, served_bridge_version
        header = (STATIC / 'frameforge-flow-v1.user.js').read_text(encoding='utf-8')[:2000]
        expected = next(line.split()[-1] for line in header.splitlines() if line.startswith('// @version'))
        self.assertEqual(expected, served_bridge_version())
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            self.assertEqual(expected, app.dispatch('GET', '/api/bridge/v1/status', {})['latest_script_version'])

    def test_bridge_takeover_from_a_busy_tab_of_the_same_project(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            project = app.dispatch('POST', '/api/projects', {'title': 'One', 'story': 'Event one. Event two.', 'style': 'realism'})
            app.service.active_project_id = project['id']
            busy = {'project_id': project['id'], 'flow_project_id': 'flow-a', 'adapter_connected': True,
                    'adapter_instance_id': 'old-tab', 'claim_adapter': True, 'running': True, 'status': 'busy'}
            app.dispatch('POST', '/api/bridge/v1/heartbeat', busy)
            claim = {**busy, 'adapter_instance_id': 'new-tab', 'running': False, 'status': 'ready'}
            waiting = app.dispatch('POST', '/api/bridge/v1/heartbeat', claim)
            self.assertTrue(waiting['handoff_pending'])
            self.assertTrue(waiting['takeover_available'])
            self.assertTrue(app.dispatch('POST', '/api/bridge/v1/heartbeat', {**claim, 'force_claim': True})['owns_adapter'])

    def test_bridge_takeover_from_a_busy_other_project_needs_confirmation(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            story = ' '.join(f'Event {i}.' for i in range(5))
            old = app.dispatch('POST', '/api/projects', {'title': 'Old', 'story': story, 'style': 'realism'})
            new = app.dispatch('POST', '/api/projects', {'title': 'New', 'story': story, 'style': 'realism'})
            busy = {'project_id': old['id'], 'flow_project_id': 'flow-a', 'adapter_connected': True,
                    'adapter_instance_id': 'old-tab', 'claim_adapter': True, 'running': True, 'status': 'busy'}
            app.dispatch('POST', '/api/bridge/v1/heartbeat', busy)
            app.service.active_project_id = new['id']
            claim = {'project_id': new['id'], 'flow_project_id': 'flow-b', 'adapter_connected': True,
                     'adapter_instance_id': 'new-tab', 'claim_adapter': True, 'running': False, 'status': 'ready'}
            refused = app.dispatch('POST', '/api/bridge/v1/heartbeat', claim)
            self.assertFalse(refused['owns_adapter'])
            self.assertTrue(refused['takeover_available'])
            taken = app.dispatch('POST', '/api/bridge/v1/heartbeat', {**claim, 'force_claim': True})
            self.assertTrue(taken['owns_adapter'])
            status = app.dispatch('GET', '/api/bridge/v1/status', {})
            self.assertEqual(new['id'], status['project_id'])
            # The old tab no longer owns the bridge.
            self.assertFalse(app.dispatch('POST', '/api/bridge/v1/heartbeat',
                                          {**busy, 'claim_adapter': False})['owns_adapter'])

    def test_bridge_v1_status_and_project_scoped_commands(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            project = app.dispatch('POST', '/api/projects', {'title': 'Bridge', 'story': ' '.join(f'Event {i}.' for i in range(5)), 'style': 'realism'})
            project_id = project['id']
            self.assertFalse(app.dispatch('GET', '/api/bridge/v1/status', {})['connected'])
            hello = {'project_id': project_id, 'flow_project_id': 'flow-project',
                     'adapter_connected': True, 'adapter_instance_id': 'active-adapter',
                     'claim_adapter': True, 'running': False, 'status': 'Готов',
                     'script_version': '0.1.43', 'scoped_scene_start': True}
            self.assertIsNone(app.dispatch('POST', '/api/bridge/v1/heartbeat', hello)['command'])
            status = app.dispatch('GET', '/api/bridge/v1/status', {})
            self.assertTrue(status['connected'])
            self.assertEqual(project_id, status['project_id'])
            self.assertEqual('0.1.43', status['script_version'])
            self.assertTrue(status['scoped_scene_start'])
            app.service.import_analysis(project_id, analysis(1, characters=False), 1)
            scene_id = app.service.detail(project_id)['scenes'][0]['id']
            scoped = app.dispatch('POST', '/api/bridge/v1/command',
                                  {'action': 'start', 'project_id': project_id, 'scene_ids': [scene_id]})
            scoped_command = app.dispatch('POST', '/api/bridge/v1/heartbeat', hello)['command']
            self.assertEqual(scoped['command_id'], scoped_command['id'])
            self.assertEqual([scene_id], scoped_command['scene_ids'])
            app.dispatch('POST', '/api/bridge/v1/heartbeat', {**hello, 'ack_command_id': scoped_command['id']})
            app.dispatch('POST', '/api/bridge/v1/heartbeat', {**hello, 'script_version': '0.1.99',
                                                              'scoped_scene_start': False})
            with self.assertRaises(DomainError):
                app.dispatch('POST', '/api/bridge/v1/command',
                             {'action': 'start', 'project_id': project_id, 'scene_ids': [scene_id]})
            app.dispatch('POST', '/api/bridge/v1/heartbeat', hello)
            with self.assertRaises(DomainError):
                app.dispatch('POST', '/api/bridge/v1/command', {'action': 'start', 'project_id': 'another'})
            sent = app.dispatch('POST', '/api/bridge/v1/command', {'action': 'start', 'project_id': project_id})
            # A second Flow tab can have its own adapter peer.  It still must not
            # consume a command claimed by the selected adapter tab.
            stale = {**hello, 'adapter_instance_id': 'stale-adapter',
                     'claim_adapter': False, 'status': 'Other adapter'}
            self.assertIsNone(app.dispatch('POST', '/api/bridge/v1/heartbeat', stale)['command'])
            command = app.dispatch('POST', '/api/bridge/v1/heartbeat', hello)['command']
            self.assertEqual(sent['command_id'], command['id'])
            self.assertEqual('start', command['action'])
            self.assertIsNone(app.dispatch('POST', '/api/bridge/v1/heartbeat',
                                           {**hello, 'ack_command_id': command['id']})['command'])

            # Checking the bridge is allowed even before its heartbeat has
            # reported the newly selected FrameForge project.  The live adapter
            # then receives the check command and claims that project.
            second = app.dispatch('POST', '/api/projects', {'title': 'Bridge second', 'story': 'Test second bridge.', 'style': 'realism'})
            second_id = second['id']
            checked = app.dispatch('POST', '/api/bridge/v1/command', {'action': 'check', 'project_id': second_id})
            rebound = app.dispatch('POST', '/api/bridge/v1/heartbeat', {**hello, 'project_id': second_id})['command']
            self.assertEqual(checked['command_id'], rebound['id'])
            self.assertEqual('check', rebound['action'])
            self.assertEqual(second_id, app.dispatch('GET', '/api/bridge/v1/status', {})['project_id'])

    def test_scene_accepts_same_location_with_small_visible_change(self):
        from PIL import ImageDraw
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            app = Application(temp_dir)
            app.service.save_settings({'unet': 'u', 'clip': 'c', 'vae': 'v'})
            project = app.service.create_project({'title': 'Story', 'story': 'Ada in Room. Event 0.', 'style': 'realism'})
            data = analysis(1, characters=True)
            data['locations'] = [{'name': 'Room', 'description': 'Cosy room.'}]
            app.service.import_analysis(project['id'], data, 1)
            detail = app.service.detail(project['id'])
            reference = png(1024, 576)
            app.service.upload_location_image(detail['locations'][0]['id'], reference)
            image = Image.open(io.BytesIO(reference)).convert('RGB')
            ImageDraw.Draw(image).rectangle((400, 200, 440, 280), fill='red')
            output = io.BytesIO()
            image.save(output, format='PNG')
            result = app.service.upload_scene_image(detail['scenes'][0]['id'], output.getvalue())
            self.assertEqual(result['scene_id'], detail['scenes'][0]['id'])


class ProjectSettingsAndVideoTests(unittest.TestCase):


    def test_horror_preset_thumbnail_exists(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        thumbnail = root / 'imagegen' / 'static' / 'presets' / 'horror.png'
        self.assertTrue(thumbnail.is_file())
        self.assertGreater(thumbnail.stat().st_size, 1000)


    def test_settings_defaults_to_deepseek(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            service = Service(temp)
            settings = service.settings()
            self.assertEqual('deepseek', settings['text_backend'])

    def test_scene_video_upload_and_delete(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            service = Service(temp)
            project = service.create_project({'title': 'Video Test', 'story': 'Event 0. Event 1.', 'style': 'realism'})
            service.import_analysis(project['id'], analysis(2), 1)
            scenes = service.detail(project['id'])['scenes']
            scene = scenes[0]
            self.assertIsNone(scene.get('video_asset_id'))

            dummy_webm = b'\x1a\x45\xdf\xa3webm_dummy_bytes'
            result = service.upload_scene_video(scene['id'], dummy_webm, filename='test.webm')
            self.assertEqual(scene['id'], result['scene_id'])
            self.assertTrue(result['video_asset_id'])

            detail = service.detail(project['id'])
            updated_scene = detail['scenes'][0]
            self.assertEqual(result['video_asset_id'], updated_scene['video_asset_id'])

            prompts = service.project_prompts(project['id'])
            self.assertTrue(prompts['scenes'][0]['has_video'])
            self.assertEqual(result['video_asset_id'], prompts['scenes'][0]['video_asset_id'])

            delete_res = service.delete_scene_video(scene['id'])
            self.assertIsNone(delete_res['video_asset_id'])
            detail_after = service.detail(project['id'])
            self.assertIsNone(detail_after['scenes'][0]['video_asset_id'])

    def test_server_scene_video_endpoint_and_mime(self):
        import base64
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            app = Application(temp)
            project = app.service.create_project({'title': 'HTTP Video Test', 'story': 'Event 0. Event 1.', 'style': 'realism'})
            app.service.import_analysis(project['id'], analysis(2), 1)
            scenes = app.service.detail(project['id'])['scenes']
            scene = scenes[0]

            dummy_mp4 = b'mp4_dummy_bytes'
            b64_data = base64.b64encode(dummy_mp4).decode()
            res = app.dispatch('POST', f'/api/scenes/{scene["id"]}/video', {'video': b64_data, 'filename': 'anim.mp4'})
            self.assertTrue(res['video_asset_id'])

            asset = app.service.asset(res['video_asset_id'])
            self.assertTrue(asset['path'].endswith('.mp4'))

            flow_res = app.dispatch('POST', '/api/flow/command', {'command': 'animate_scene', 'scene_id': scene['id']})
            self.assertEqual('animate_scene', flow_res['queued_command'])

    def test_camera_settings_migration_and_project_defaults(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            service = Service(temp)
            p_default = service.create_project({'title': 'Def Cam', 'story': 'Event 0.', 'style': 'realism'})
            self.assertEqual('cinema', p_default.get('camera_mode'))
            self.assertEqual('steady', p_default.get('camera_pacing'))
            self.assertEqual('16:9', p_default.get('aspect_ratio'))

            p_custom = service.create_project({
                'title': 'Custom Cam', 'story': 'Event 0.', 'style': 'realism',
                'camera_mode': 'portrait', 'camera_pacing': 'fast', 'aspect_ratio': '21:9'
            })
            self.assertEqual('portrait', p_custom.get('camera_mode'))
            self.assertEqual('fast', p_custom.get('camera_pacing'))
            self.assertEqual('21:9', p_custom.get('aspect_ratio'))

            updated = service.update_camera_settings(p_default['id'], {
                'camera_mode': 'dynamic', 'camera_pacing': 'slow', 'aspect_ratio': '9:16'
            })
            self.assertEqual('dynamic', updated['camera_mode'])
            self.assertEqual('slow', updated['camera_pacing'])
            self.assertEqual('9:16', updated['aspect_ratio'])

    def test_server_analyse_action_updates_camera_settings(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            app = Application(temp)
            project = app.service.create_project({'title': 'Analyse Cam', 'story': 'Event 0. Event 1.', 'style': 'realism'})
            self.assertEqual('cinema', project['camera_mode'])
            res = app.dispatch('POST', f'/api/projects/{project["id"]}/analyse', {
                'target': 2, 'camera_mode': 'panorama', 'camera_pacing': 'slow', 'aspect_ratio': '21:9'
            })
            self.assertTrue(res.get('generation_id'))
            reloaded = app.service.project(project['id'])
            self.assertEqual('panorama', reloaded['camera_mode'])
            self.assertEqual('slow', reloaded['camera_pacing'])
            self.assertEqual('21:9', reloaded['aspect_ratio'])


if __name__ == '__main__':
    unittest.main()
