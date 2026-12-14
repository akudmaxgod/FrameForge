"""Historical provider and storyboard adapter tests kept for reference."""

import copy
import io
import json
import tempfile
import threading
import unittest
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
from imagegen.service import Service
from imagegen.providers import (build_workflow, ProviderError, ComfyProvider, GeminiTextProvider, GoogleNanoBananaProvider, GroqProvider,
                                story_segments, story_character_context, attach_exact_sources, normalize_analysis,
                                analysis_schema_for_segments, chunk_segments,
                                allocate_scene_counts, subdivide_analysis_jobs,
                                expand_storyboard_scenes, prioritize_active_story_characters, LlamaCppProvider,
                                camera_director_prompt)
from imagegen.worker import Worker, ResourceSafetyError, ContentRejectedError
from imagegen.server import Application, make_server
from imagegen.runtime import RuntimeManager
from imagegen.cast import CharacterEntityResolver
from tests.app_fixtures import analysis, panel_png, png, split_png


class AnalysisNormalizationTests(unittest.TestCase):
    def test_acoustic_label_never_stays_in_scene_cast(self):
        story = 'Дэн услышал голос Майка в лесу. Майк был его старшим братом.'
        result = prioritize_active_story_characters({
            'characters': [{'name': 'Голос Майка', 'description': 'Offscreen voice.', 'wardrobe': {}}],
            'scenes': [{
                'characters': ['Голос Майка'],
                'characters_present': ['Дэн'],
                'source_quote': 'Дэн услышал голос Майка в лесу.',
                'beat': 'Дэн слышит голос.',
            }],
        }, story)
        self.assertNotIn('Голос Майка', result['scenes'][0]['characters'])
        self.assertEqual([], result['scenes'][0]['character_ids'])

    def test_active_children_replace_deceased_character_slots_and_link_to_their_events(self):
        story = ('Анна живёт одна. Её муж умер три года назад. Дочь пришла к Анне и сказала, '
                 'что она с Андреем, сыном Анны, приняла решение.')
        data = {'world': 'Modern town', 'locations': [], 'characters': [
                    {'name': 'Anna', 'description': 'Woman, 72 years old.', 'wardrobe': {}},
                    {'name': 'Husband', 'description': 'Man who passed away three years ago.', 'wardrobe': {}},
                    {'name': 'Daughter', 'description': 'Woman in her 30s, Anna’s daughter.', 'wardrobe': {}}],
                'scenes': [
                    {'source_quote': 'Её муж умер три года назад.', 'beat': 'Anna remembers her husband.',
                     'characters': ['Anna', 'Husband'], 'wardrobe': {'Husband': 'coat'}, 'visible_people': 1},
                    {'source_quote': 'Дочь пришла к Анне и сказала, что она с Андреем, сыном Анны, приняла решение.',
                     'beat': 'The daughter speaks with Anna and Andrei.', 'characters': ['Anna', 'Daughter'],
                     'wardrobe': {}, 'visible_people': 2}]}
        result = prioritize_active_story_characters(data, story)
        self.assertEqual(['Анна', 'Daughter', 'Son'], [item['name'] for item in result['characters']])
        self.assertEqual(['Анна'], result['scenes'][0]['characters'])
        self.assertEqual(['Анна', 'Daughter', 'Son'], result['scenes'][1]['characters'])
        self.assertEqual(3, result['scenes'][1]['visible_people'])

    def test_active_captain_is_stable_when_analyser_omits_the_role(self):
        story = 'Thomas tends the lighthouse at night. The captain arrives by boat and warns Thomas of the storm.'
        data = {'world': 'Stormy coast', 'locations': [],
                'characters': [{'name': 'Thomas', 'description': 'Adult man, lighthouse keeper.', 'wardrobe': {}}],
                'scenes': [
                    {'source_quote': 'Thomas tends the lighthouse at night.', 'beat': 'Thomas tends the lighthouse.',
                     'characters': ['Thomas'], 'wardrobe': {}, 'visible_people': 1},
                    {'source_quote': 'The captain arrives by boat and warns Thomas of the storm.',
                     'beat': 'The captain warns Thomas.', 'characters': ['Thomas'], 'wardrobe': {}, 'visible_people': 1}]}
        result = prioritize_active_story_characters(data, story)
        self.assertEqual(['Thomas', 'Captain'], [item['name'] for item in result['characters']])
        self.assertEqual(['Thomas', 'Captain'], result['scenes'][1]['characters'])
        self.assertEqual(2, result['scenes'][1]['visible_people'])

    def test_source_ids_become_exact_quotes_in_story_order(self):
        story = 'First event happened. Second event happened! Third event followed?'
        segments = story_segments(story)
        data = {'scenes': [{'source_id': 2}, {'source_id': 0}, {'source_id': 1}]}
        result = attach_exact_sources(data, segments)
        self.assertEqual([scene['source_quote'] for scene in result['scenes']], segments)
        self.assertTrue(all('source_id' not in scene for scene in result['scenes']))

    def test_markdown_project_notes_are_context_not_storyboard_scenes(self):
        story = '''# Кастрюля семи огней
Жанр: городское фэнтези
Визуальный стиль: cinematic
## Главный герой
Антон — молодой человек двадцати пяти лет, с короткими тёмными волосами.
## Сценарий
### Сцена 1
Антон входит в тёмный двор.
### Сцена 2
Он замечает старую кастрюлю у стены.'''
        self.assertEqual(
            ['Антон входит в тёмный двор.', 'Он замечает старую кастрюлю у стены.'],
            story_segments(story))
        context = story_character_context(story)
        self.assertIn('Антон — молодой человек двадцати пяти лет', context)
        self.assertNotIn('Жанр:', context)
        self.assertNotIn('Визуальный стиль:', context)

    def test_pronoun_without_cast_cannot_create_an_unknown_person(self):
        scene = {'source_quote': 'The laptop screen flickers on the table.',
                 'beat': 'His face shows fatigue as he looks around.',
                 'characters': [], 'wardrobe': {}, 'visible_people': 1}
        self.assertFalse(scene_has_explicit_unbound_person(scene, ['Alexey']))
        result = normalize_analysis({'characters': [{'name': 'Alexey', 'description': 'Man', 'wardrobe': {}}],
                                     'locations': [], 'props': [], 'scenes': [scene]})
        self.assertEqual([], result['scenes'][0]['characters'])
        self.assertEqual(0, result['scenes'][0]['visible_people'])

    def test_collapsed_source_selection_is_spread_across_whole_story(self):
        segments = [f'Part {index}.' for index in range(8)]
        data = {'scenes': [{'source_id': 3} for _ in range(4)]}
        result = attach_exact_sources(data, segments)
        self.assertEqual(['Part 0.', 'Part 2.', 'Part 5.', 'Part 7.'],
                         [scene['source_quote'] for scene in result['scenes']])

    def test_repeated_final_story_moment_is_replaced_with_ordered_coverage(self):
        segments = [f'Part {index}.' for index in range(8)]
        data = {'scenes': [{'source_id': source_id, 'beat': 'The woman walks away from the house.',
                            'location': 'Street', 'time': 'Dusk', 'shot': 'Wide',
                            'continuity_before': '', 'continuity_after': '',
                            'characters': [], 'wardrobe': {}}
                           for source_id in (0, 1, 2, 3, 6, 6)]}
        result = attach_exact_sources(data, segments)
        self.assertEqual(['Part 0.', 'Part 1.', 'Part 3.', 'Part 4.', 'Part 6.', 'Part 7.'],
                         [scene['source_quote'] for scene in result['scenes']])
        self.assertEqual('Visually depict this exact story event: Part 4.', result['scenes'][3]['beat'])

    def test_surplus_frames_are_distributed_in_order_instead_of_looping_from_the_final_scene(self):
        segments = ['First.', 'Second.', 'Third.']
        data = {'scenes': [{'source_id': 2, 'beat': f'Recycled event {index}',
                            'location': 'Wrong place', 'time': 'Wrong time', 'shot': 'Wrong shot',
                            'continuity_before': 'Wrong', 'continuity_after': 'Wrong'}
                           for index in range(7)]}
        result = attach_exact_sources(data, segments)
        self.assertEqual(['First.', 'First.', 'First.', 'Second.', 'Second.', 'Third.', 'Third.'],
                         [scene['source_quote'] for scene in result['scenes']])
        self.assertEqual('Visually depict this exact story event: First.', result['scenes'][0]['beat'])
        self.assertIn('different from the preceding frame', result['scenes'][2]['beat'])

    def test_attach_exact_sources_preserves_consecutive_scenes_from_start(self):
        segments = [f'Sentence {index}.' for index in range(20)]
        data = {'scenes': [{'source_id': index, 'beat': f'Beat {index}',
                            'location': 'Room', 'time': 'Day', 'shot': 'Medium',
                            'continuity_before': '', 'continuity_after': '',
                            'characters': [], 'wardrobe': {}}
                           for index in range(5)]}
        result = attach_exact_sources(data, segments)
        self.assertEqual([f'Sentence {index}.' for index in range(5)],
                         [scene['source_quote'] for scene in result['scenes']])

    def test_exact_wardrobe_description_is_mapped_to_declared_key(self):
        data = {'characters': [{'name': 'Mira', 'wardrobe': {'coat': 'Long blue coat'}}],
                'scenes': [{'characters': ['Mira'], 'wardrobe': {'Mira': 'Long blue coat'}}]}
        self.assertEqual(normalize_analysis(data)['scenes'][0]['wardrobe'], {'Mira': 'coat'})

    def test_empty_wardrobe_placeholder_is_removed_only_when_bible_is_empty(self):
        data = {'characters': [{'name': 'Cat', 'wardrobe': {}}],
                'scenes': [{'characters': ['Cat'], 'wardrobe': {'Cat': '{}'}}]}
        self.assertEqual(normalize_analysis(data)['scenes'][0]['wardrobe'], {})

    def test_outfit_assignment_restores_omitted_scene_character(self):
        data = {'world': 'Modern city',
                'characters': [{'name': 'Anton', 'description': 'Young man',
                                'wardrobe': {'daily': 'Blue jacket'}}],
                'scenes': [{'beat': 'Anton finds a pot', 'source_quote': 'Anton finds a pot.',
                            'characters': [], 'wardrobe': {'Anton': 'daily'},
                            'location': 'Courtyard', 'time': 'Morning', 'shot': 'Wide',
                            'continuity_before': '', 'continuity_after': ''}]}
        result = normalize_analysis(data)
        self.assertEqual(result['scenes'][0]['characters'], ['Anton'])
        self.assertEqual(result['scenes'][0]['wardrobe'], {'Anton': 'daily'})
        self.assertIs(validate_analysis(result, 'Anton finds a pot.'), result)

    def test_object_only_scene_drops_analyser_phantom_person(self):
        quote = 'На журнальном столике мерцает экран забытого ноутбука.'
        data = {'world': 'A dim apartment',
                'characters': [{'name': 'Alexey', 'description': 'A man', 'wardrobe': {}}],
                'locations': [{'name': 'Living room', 'description': 'A dark living room'}],
                'scenes': [{'beat': 'A faint glow flickers from the laptop screen on the coffee table.',
                            'source_quote': quote, 'characters': [], 'wardrobe': {},
                            'location': 'Living room', 'location_ref': 'Living room',
                            'time': 'Night', 'shot': 'Wide', 'emotion': 'quiet',
                            'continuity_before': 'The room is dim.',
                            'continuity_after': 'Alexey bursts through the doorway.',
                            'visible_people': 1}]}
        result = normalize_analysis(data)
        self.assertEqual(0, result['scenes'][0]['visible_people'])
        self.assertIs(validate_analysis(result, quote), result)
        prompt = compile_flow_prompt({'style': 'cinematic'}, result['scenes'][0],
                                     characters=[], locations=result['locations'])
        self.assertIn('Uninhabited scene, empty setting, no people, no characters', prompt)

    def test_scene_character_names_are_canonicalized_and_deduplicated(self):
        data = {'world': 'Modern city',
                'characters': [{'name': 'Anton', 'description': 'Young man',
                                'wardrobe': {'daily': 'Blue jacket'}}],
                'scenes': [{'beat': 'Anton meets a passerby',
                            'source_quote': 'Anton meets a passerby.',
                            'characters': [' anton ', 'Anton', 'ANTON', 'Passerby'],
                            'wardrobe': {' anton ': 'daily', 'Passerby': 'street'},
                            'location': 'Street', 'time': 'Morning', 'shot': 'Wide',
                            'continuity_before': '', 'continuity_after': ''}]}
        result = normalize_analysis(data)
        self.assertEqual(result['scenes'][0]['characters'], ['Anton'])
        self.assertEqual(result['scenes'][0]['wardrobe'], {'Anton': 'daily'})
        self.assertIs(validate_analysis(result, 'Anton meets a passerby.'), result)

    def test_duplicate_character_bible_entries_are_merged(self):
        data = {'characters': [
                    {'name': ' Mira ', 'description': 'Woman', 'wardrobe': {'day': 'Blue coat'}},
                    {'name': 'MIRA', 'description': 'Woman', 'wardrobe': {'night': 'Black coat'}}],
                'scenes': [{'characters': ['mira'], 'wardrobe': {'MIRA': 'night'}}]}
        result = normalize_analysis(data)
        self.assertEqual(len(result['characters']), 1)
        self.assertEqual(result['characters'][0]['name'], 'Mira')
        self.assertEqual(result['scenes'][0]['characters'], ['Mira'])
        self.assertEqual(result['scenes'][0]['wardrobe'], {'Mira': 'night'})

    def test_concrete_scene_location_missing_from_bible_is_added_and_linked(self):
        data = {'locations': [{'name': 'Family house', 'description': 'Old family home.'}],
                'scenes': [{'location': 'Hospital room', 'location_ref': '',
                            'beat': 'The woman recovers after surgery.', 'characters': [], 'wardrobe': {}}]}
        result = normalize_analysis(data)
        self.assertEqual(['Family house', 'Hospital room'], [item['name'] for item in result['locations']])
        self.assertEqual('Hospital room', result['scenes'][0]['location_ref'])

    def test_bank_vault_and_safe_deposit_box_are_one_location(self):
        data = {'locations': [{'name': 'Bank Vault', 'description': 'Secure bank room.'}],
                'scenes': [{'location': 'Bank Safe Deposit Box', 'location_ref': '',
                            'beat': 'She opens the deposit box.', 'characters': [], 'wardrobe': {}}]}
        result = normalize_analysis(data)
        self.assertEqual(['Bank Vault'], [item['name'] for item in result['locations']])
        self.assertEqual('Bank Vault', result['scenes'][0]['location_ref'])

    def test_separate_clothing_items_become_one_complete_outfit(self):
        data = {'characters': [{'name': 'Anna', 'wardrobe': {
                    'blue_coat': 'long blue wool coat', 'red_scarf': 'red knitted scarf',
                    'dark_pants': 'dark practical trousers', 'leather_bag': 'brown leather shoulder bag'}}],
                'scenes': [{'characters': ['Anna'], 'wardrobe': {
                    'Anna': 'blue_coat, red_scarf, dark_pants, leather_bag'}}]}
        result = normalize_analysis(data)
        outfit = result['scenes'][0]['wardrobe']['Anna']
        self.assertTrue(outfit.startswith('look_blue_coat_red_scarf_dark_pants_leather_bag_'))
        self.assertIn('long blue wool coat', result['characters'][0]['wardrobe'][outfit])

    def test_large_item_inventory_is_pruned_to_used_complete_outfits(self):
        items = {f'item_{index}': f'garment {index}' for index in range(16)}
        first = ', '.join(f'item_{index}' for index in range(8))
        second = ', '.join(f'item_{index}' for index in range(8, 16))
        data = {'characters': [{'name': 'Anna', 'description': 'Explorer', 'wardrobe': items}],
                'scenes': [
                    {'characters': ['Anna'], 'wardrobe': {'Anna': first}},
                    {'characters': ['Anna'], 'wardrobe': {'Anna': second}}]}
        result = normalize_analysis(data)
        self.assertEqual(2, len(result['characters'][0]['wardrobe']))
        self.assertTrue(all(key.startswith('look_') for key in result['characters'][0]['wardrobe']))

    def test_excess_scene_outfits_are_compacted_to_twelve(self):
        wardrobe = {f'look_{index}': f'blue travel outfit version {index}' for index in range(13)}
        scenes = [{'characters': ['Anna'], 'wardrobe': {'Anna': f'look_{index}'}}
                  for index in range(13)]
        data = {'characters': [{'name': 'Anna', 'wardrobe': wardrobe}], 'scenes': scenes}
        result = normalize_analysis(data)
        self.assertEqual(12, len(result['characters'][0]['wardrobe']))
        self.assertTrue(all(scene['wardrobe']['Anna'] in result['characters'][0]['wardrobe']
                            for scene in result['scenes']))

    def test_requested_scene_count_is_constrained_by_schema(self):
        scenes = analysis_schema_for_segments(4, 3)['properties']['scenes']
        self.assertEqual((scenes['minItems'], scenes['maxItems']), (3, 3))

    def test_long_story_chunks_and_scene_allocation_are_bounded(self):
        segments = ['x' * 8000 + '.' for _ in range(8)]
        chunks = chunk_segments(segments)
        counts = allocate_scene_counts(chunks, 20)
        self.assertTrue(all(sum(len(value) for value in chunk) <= 24003 for chunk in chunks))
        self.assertEqual(sum(counts), 20)
        self.assertTrue(all(value >= 1 for value in counts))

    def test_large_storyboard_analysis_stays_within_local_model_scene_limit(self):
        chunks = [[f'Beat {index}.' for index in range(80)]]
        jobs = subdivide_analysis_jobs(chunks, [240])
        self.assertEqual(240, sum(count for _, count in jobs))
        self.assertTrue(all(count <= 16 for _, count in jobs))
        self.assertTrue(all(part for part, _ in jobs))

    def test_compact_analysis_expands_to_ordered_video_shots(self):
        result = analysis(2, characters=False)
        result['scenes'][0]['source_quote'] = 'Event 0.'
        result['scenes'][1]['source_quote'] = 'Event 1.'
        expanded = expand_storyboard_scenes(result, 240)
        self.assertEqual(240, len(expanded['scenes']))
        quotes = [scene['source_quote'] for scene in expanded['scenes']]
        self.assertEqual(quotes, sorted(quotes))
        self.assertIn('Close meaningful detail', [scene['shot'] for scene in expanded['scenes']])

    def test_chunk_merge_resolves_wardrobe_key_collision(self):
        base = {'world': 'World', 'characters': [{'name': 'Mira', 'description': 'Woman',
                'wardrobe': {'travel': 'Blue coat'}}], 'scenes': [
                {'beat': 'First', 'source_quote': 'First.', 'characters': ['Mira'],
                 'wardrobe': {'Mira': 'travel'}, 'location': '', 'time': '', 'shot': '',
                 'continuity_before': '', 'continuity_after': ''}]}
        later = copy.deepcopy(base)
        later['characters'][0]['wardrobe'] = {'travel': 'Red coat'}
        later['scenes'][0]['source_quote'] = 'Second.'
        merged = LlamaCppProvider._merge_analyses([base, later], 'First. Second.')
        self.assertEqual(merged['characters'][0]['wardrobe'],
                         {'travel': 'Blue coat', 'travel_2': 'Red coat'})
        self.assertEqual(merged['scenes'][1]['wardrobe']['Mira'], 'travel_2')

    def test_chunk_merge_keeps_locations_referenced_by_scenes(self):
        base = {'world': 'World', 'characters': [],
                'locations': [{'name': 'Hospital room',
                               'description': 'Quiet room with a single bed and a window.'}],
                'scenes': [{'beat': 'The room is quiet', 'source_quote': 'First.',
                            'characters': [], 'wardrobe': {}, 'location': 'Hospital room',
                            'location_ref': 'Hospital room', 'time': 'Night', 'shot': 'Wide',
                            'continuity_before': '', 'continuity_after': ''}]}
        later = copy.deepcopy(base)
        later['scenes'][0]['source_quote'] = 'Second.'
        merged = LlamaCppProvider._merge_analyses([base, later], 'First. Second.')
        self.assertEqual(['Hospital room'], [item['name'] for item in merged['locations']])
        self.assertEqual(['Hospital room', 'Hospital room'],
                         [scene['location_ref'] for scene in merged['scenes']])

    def test_chunk_merge_deduplicates_character_and_location_variations(self):
        base = {'world': 'World',
                'characters': [{'name': 'Commander', 'description': 'Adult pilot in his 40s.', 'wardrobe': {}},
                               {'name': 'Co-pilot', 'description': 'Adult co-pilot in his 30s.', 'wardrobe': {}}],
                'locations': [{'name': 'Cockpit', 'description': 'Flight deck of the plane.'}],
                'scenes': [{'beat': 'Commander checks radar', 'source_quote': 'First.',
                            'characters': ['Commander', 'Co-pilot'], 'wardrobe': {},
                            'location': 'Cockpit', 'location_ref': 'Cockpit',
                            'time': 'Night', 'shot': 'Medium', 'continuity_before': '', 'continuity_after': ''}]}
        later = {'world': 'World',
                 'characters': [{'name': 'Commander Alexei', 'description': 'Adult pilot Alexei.', 'wardrobe': {}}],
                 'locations': [{'name': 'Airplane cockpit', 'description': 'Cockpit of the airplane.'}],
                 'scenes': [{'beat': 'Commander Alexei spots lights', 'source_quote': 'Second.',
                             'characters': ['Commander Alexei'], 'wardrobe': {},
                             'location': 'Airplane cockpit', 'location_ref': 'Airplane cockpit',
                             'time': 'Night', 'shot': 'Close', 'continuity_before': '', 'continuity_after': ''}]}
        merged = LlamaCppProvider._merge_analyses([base, later], 'First. Second.')
        self.assertEqual(['Commander', 'Co-pilot'], [c['name'] for c in merged['characters']])
        self.assertEqual(['Cockpit'], [loc['name'] for loc in merged['locations']])
        self.assertEqual(['Commander', 'Co-pilot'], merged['scenes'][0]['characters'])
        self.assertEqual(['Commander'], merged['scenes'][1]['characters'])
        self.assertEqual('Cockpit', merged['scenes'][0]['location_ref'])
        self.assertEqual('Cockpit', merged['scenes'][1]['location_ref'])
        self.assertEqual('Cockpit', merged['scenes'][1]['location'])

    def test_normalize_analysis_deduplicates_alias_characters_and_locations(self):
        data = {
            'world': 'Aviation mystery',
            'characters': [
                {'name': 'Commander', 'description': 'Pilot', 'wardrobe': {}},
                {'name': 'Commander Alexei', 'description': 'Detailed description of Commander Alexei', 'wardrobe': {}},
                {'name': 'Co-pilot', 'description': 'First officer', 'wardrobe': {}}
            ],
            'locations': [
                {'name': 'Cockpit', 'description': 'Flight deck'},
                {'name': 'Airplane cockpit', 'description': 'Enclosed cockpit with dials'}
            ],
            'scenes': [
                {'beat': 'First', 'source_quote': 'First.', 'characters': ['Commander Alexei', 'Co-pilot'],
                 'location': 'Airplane cockpit', 'location_ref': 'Airplane cockpit', 'wardrobe': {}}
            ]
        }
        result = normalize_analysis(data)
        self.assertEqual(['Commander', 'Co-pilot'], [c['name'] for c in result['characters']])
        self.assertEqual(['Cockpit'], [l['name'] for l in result['locations']])
        self.assertEqual(['Commander', 'Co-pilot'], result['scenes'][0]['characters'])
        self.assertEqual('Cockpit', result['scenes'][0]['location_ref'])
        self.assertEqual('Cockpit', result['scenes'][0]['location'])

    def test_illustration_mode_removes_reference_subjects(self):
        provider = LlamaCppProvider('http://127.0.0.1:1')
        provider._analyse_segments = lambda project, segments, target: analysis(1)
        result = provider.analyse({'story': 'Event 0.', 'style': 'painting', 'idea': '',
                                   'mode': 'illustration'}, 1)
        self.assertEqual([], result['characters'])
        self.assertEqual([], result['scenes'][0]['characters'])
        self.assertEqual({}, result['scenes'][0]['wardrobe'])

    def test_long_story_frame_budget_samples_through_the_ending(self):
        provider = LlamaCppProvider('http://127.0.0.1:1')
        captured = []

        def analyse_intro(_project, segments, target):
            captured.extend(segments)
            result = analysis(target, characters=False)
            for index, scene in enumerate(result['scenes']):
                scene['source_quote'] = segments[index]
            return result

        provider._analyse_segments = analyse_intro
        story = ' '.join(f'Event {index}.' for index in range(30))
        result = provider.analyse({'story': story, 'style': 'painting', 'idea': '',
                                   'mode': 'characters', 'analysis_evidence_budget': 20}, 20)
        self.assertEqual(20, len(result['scenes']))
        self.assertEqual('Event 0.', captured[0])
        self.assertEqual('Event 29.', captured[-1])
        self.assertEqual(20, len(captured))
        self.assertEqual(captured, [scene['source_quote'] for scene in result['scenes']])

    def test_object_mode_is_sent_to_the_analyser(self):
        class Capture:
            headers = {}
            def json(inner, path, payload):
                inner.payload = payload
                content = {'world': 'City', 'characters': [], 'scenes': [{
                    'beat': 'A landmark appears', 'source_id': 0, 'characters': [], 'wardrobe': {},
                    'location': 'City', 'time': 'Day', 'shot': 'Wide',
                    'continuity_before': '', 'continuity_after': ''}]}
                return {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(content)}}]}
        provider = LlamaCppProvider('http://127.0.0.1:1')
        provider.http = Capture()
        provider._analyse_segments({'story': 'A landmark appears.', 'style': 'realism',
                                    'idea': '', 'mode': 'objects'}, ['A landmark appears.'], 1)
        prompt = provider.http.payload['messages'][0]['content']
        self.assertIn('Object mode', prompt)
        self.assertIn('landmarks, vehicles or architectural structures', prompt)
        self.assertEqual(1800, provider.http.payload['max_tokens'])
        self.assertEqual({'enable_thinking': False}, provider.http.payload['chat_template_kwargs'])
        schema = provider.http.payload['response_format']['json_schema']['schema']
        self.assertEqual(600, schema['properties']['world']['maxLength'])
        self.assertEqual(0, schema['properties']['characters']['items']['properties']['wardrobe']['maxProperties'])
        self.assertFalse(schema['properties']['characters']['items']['properties']['wardrobe']['additionalProperties'])
        self.assertFalse(schema['properties']['scenes']['items']['properties']['wardrobe']['additionalProperties'])
        self.assertEqual(700, schema['properties']['scenes']['items']['properties']['beat']['maxLength'])
        self.assertIn('emotion', schema['properties']['scenes']['items']['required'])


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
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

    def test_legacy_face_detailer_is_disabled_before_gpu_submission(self):
        class FakeRuntime:
            def ensure_comfy(self, _settings):
                return None
        class FakeComfy:
            graph = None
            def __init__(self, _url):
                pass
            def health(self):
                return {'ok': True}
            def validate(self, graph):
                type(self).graph = graph
            def submit(self, _graph, _client_id):
                return 'provider-job-1'

        project = self.import_story(characters=False)
        batch = self.service.batch(project['id'], 'legacy-detail', [project['scenes'][0]['id']])
        generation = self.service.db.one('SELECT * FROM generations WHERE batch_id=?', (batch['id'],))
        snapshot = json.loads(generation['snapshot'])
        snapshot['detail_faces'] = True
        snapshot['template_version'] = 1
        with self.service.db.transaction() as connection:
            connection.execute('UPDATE generations SET snapshot=? WHERE id=?', (dump(snapshot), generation['id']))
        worker = Worker(self.service, provider_factory=FakeComfy, runtime=FakeRuntime())
        worker._assert_gpu_safe = lambda: None
        worker.tick()
        stored = json.loads(self.service.db.one('SELECT snapshot FROM generations WHERE id=?', (generation['id'],))['snapshot'])
        self.assertFalse(stored['detail_faces'])
        self.assertNotIn('FaceDetailer', [item['class_type'] for item in FakeComfy.graph.values()])

    def test_gpu_safety_alarm_pauses_the_batch_before_submission(self):
        class FakeRuntime:
            def ensure_comfy(self, _settings):
                raise AssertionError('GPU backend must not start when the thermal gate is closed')
        project = self.import_story(count=2, characters=False)
        batch = self.service.batch(project['id'], 'thermal-gate')
        generation = self.service.db.one('SELECT * FROM generations WHERE batch_id=?', (batch['id'],))
        worker = Worker(self.service, runtime=FakeRuntime())
        worker._assert_gpu_safe = lambda: (_ for _ in ()).throw(ResourceSafetyError('GPU too hot'))
        worker.tick()
        self.assertEqual('resource_degraded', self.service.db.one('SELECT state FROM generations WHERE id=?', (generation['id'],))['state'])
        self.assertEqual('paused', self.service.db.one('SELECT state FROM batches WHERE id=?', (batch['id'],))['state'])

    def test_image_generation_reports_progress_through_submission(self):
        class FakeComfy:
            def __init__(self, _url):
                pass
            def health(self):
                return {'ok': True}
            def validate(self, _graph):
                return None
            def submit(self, _graph, _client_id):
                return 'provider-job-1'

        project = self.import_story(characters=False)
        self.service.batch(project['id'], 'progress')
        Worker(self.service, provider_factory=FakeComfy).tick()
        generation = self.service.detail(project['id'])['generations'][0]
        self.assertEqual('running', generation['state'])
        self.assertEqual('В очереди ComfyUI', generation['progress']['stage'])
        self.assertEqual(32, generation['progress']['percent'])

    def test_content_rejection_keeps_retrying_with_a_fresh_seed(self):
        class AcceptedByProvider:
            def __init__(self, _url):
                pass
            def status(self, _prompt_id):
                return {'state': 'succeeded', 'image': 'image-id'}
            def fetch(self, _image_id):
                return png()

        project = self.import_story(characters=False)
        self.service.batch(project['id'], 'keep-retrying', [project['scenes'][0]['id']])
        generation = self.service.db.one('SELECT * FROM generations WHERE scene_id=?', (project['scenes'][0]['id'],))
        Worker(self.service).update(generation, state='running', provider_id='prompt-id', attempts=2)
        worker = Worker(self.service, provider_factory=AcceptedByProvider)
        worker.save_image = lambda *_args: (_ for _ in ()).throw(ContentRejectedError('Rejected composition'))
        worker.monitor(self.service.db.one('SELECT * FROM generations WHERE id=?', (generation['id'],)))
        retried = self.service.db.one('SELECT * FROM generations WHERE id=?', (generation['id'],))
        self.assertEqual('queued', retried['state'])
        self.assertIsNone(retried['error'])
        self.assertIn('вариант №3', json.loads(retried['progress'])['stage'])


class WorkflowTests(unittest.TestCase):
    def test_zero_one_two_three_references_preserve_order(self):
        profile = {'unet':'flux.gguf','clip':'clip.gguf','vae':'vae','width':1024,'height':576}
        for count in range(4):
            graph = build_workflow(profile,'prompt',123,[f'{i}.png' for i in range(count)],'prefix')
            inputs = [graph[str(20+i*4)]['inputs']['image'] for i in range(count)]
            self.assertEqual([f'{i}.png' for i in range(count)], inputs)
            self.assertEqual(4, graph['8']['inputs']['steps'])
            self.assertEqual('flux2', graph['2']['inputs']['type'])
            self.assertEqual('EmptyFlux2LatentImage', graph['5']['class_type'])
            if count:
                self.assertEqual(0.85, graph['21']['inputs']['megapixels'])

    def test_face_detailer_reuses_locked_portrait_conditioning(self):
        profile = {'unet':'flux.gguf','clip':'clip.gguf','vae':'vae','width':1024,'height':576}
        graph = build_workflow(profile, 'prompt', 123, ['portrait.png'], 'prefix', True)
        self.assertEqual('UltralyticsDetectorProvider', graph['14']['class_type'])
        self.assertEqual('bbox/face_yolov8m.pt', graph['14']['inputs']['model_name'])
        self.assertEqual(['23', 0], graph['15']['inputs']['positive'])
        self.assertEqual(['15', 0], graph['12']['inputs']['images'])
        self.assertEqual(0.22, graph['15']['inputs']['denoise'])


class GoogleNanoBananaTests(unittest.TestCase):
    def test_provider_requires_api_key(self):
        with self.assertRaises(DomainError):
            GoogleNanoBananaProvider('')

    def test_service_settings_accepts_google_backend(self):
        with tempfile.TemporaryDirectory() as temp:
            service = Service(temp)
            updated = service.save_settings({
                'image_backend': 'google_nanobanana',
                'google_api_key': 'test_key_12345',
                'google_model': 'gemini-3.1-flash-image'
            })
            self.assertEqual('google_nanobanana', updated['image_backend'])
            self.assertEqual('test_key_12345', updated['google_api_key'])
            self.assertEqual('gemini-3.1-flash-image', updated['google_model'])

    def test_worker_generates_image_with_google_provider(self):
        import base64
        with tempfile.TemporaryDirectory() as temp:
            service = Service(temp)
            service.save_settings({
                'image_backend': 'google_nanobanana',
                'google_api_key': 'mock_key',
                'google_model': 'gemini-3.1-flash-image'
            })
            project = service.create_project({'title': 'Test Cloud', 'story': 'Event 0.', 'style': 'Cinematic', 'mode': 'illustration'})
            service.import_analysis(project['id'], analysis(count=1, characters=False), 1)
            scenes = service.detail(project['id'])['scenes']
            batch = service.batch(project['id'], 'idem_google_1', [scenes[0]['id']])
            generation = service.db.one('SELECT * FROM generations WHERE batch_id=?', (batch['id'],))
            gen_id = generation['id']

            test_png_bytes = png(1024, 576)
            mock_resp = {
                'candidates': [
                    {
                        'content': {
                            'parts': [
                                {
                                    'inlineData': {
                                        'mimeType': 'image/png',
                                        'data': base64.b64encode(test_png_bytes).decode('ascii')
                                    }
                                }
                            ]
                        }
                    }
                ]
            }

            class MockResponse:
                def read(self):
                    return json.dumps(mock_resp).encode('utf-8')
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    pass

            worker = Worker(service)
            original_urlopen = urllib.request.urlopen
            try:
                urllib.request.urlopen = lambda req, timeout=60: MockResponse()
                worker.prepare(generation)
            finally:
                urllib.request.urlopen = original_urlopen

            updated_gen = service.db.one('SELECT * FROM generations WHERE id=?', (gen_id,))
            self.assertEqual('succeeded', updated_gen['state'])
            self.assertIsNotNone(updated_gen['asset_id'])
            asset = service.asset(updated_gen['asset_id'])
            self.assertTrue((service.root / asset['path']).exists())


class PollinationsTests(unittest.TestCase):
    def test_provider_generate_success(self):
        from imagegen.providers import PollinationsProvider
        provider = PollinationsProvider(model='flux-realism')
        test_png_bytes = png(1024, 576)

        class MockResponse:
            def read(self):
                return test_png_bytes
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass

        original_urlopen = urllib.request.urlopen
        try:
            urllib.request.urlopen = lambda req, timeout=90: MockResponse()
            result = provider.generate('a cute cat', width=1024, height=576, seed=42)
            self.assertIsInstance(result, bytes)
            with Image.open(io.BytesIO(result)) as img:
                self.assertEqual((1024, 576), img.size)
        finally:
            urllib.request.urlopen = original_urlopen

    def test_service_pollinations_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            service = Service(temp)
            saved = service.save_settings({
                'image_backend': 'pollinations',
                'pollinations_model': 'flux-realism'
            })
            self.assertEqual('pollinations', saved['image_backend'])
            self.assertEqual('flux-realism', saved['pollinations_model'])
            self.assertEqual('pollinations', service.settings()['image_backend'])

    def test_worker_pollinations_generation(self):
        with tempfile.TemporaryDirectory() as temp:
            service = Service(temp)
            service.save_settings({
                'image_backend': 'pollinations',
                'pollinations_model': 'flux'
            })
            project = service.create_project({'title': 'Test Pollinations', 'story': 'Event 0.', 'style': 'Cinematic', 'mode': 'illustration'})
            service.import_analysis(project['id'], analysis(count=1, characters=False), 1)
            scenes = service.detail(project['id'])['scenes']
            batch = service.batch(project['id'], 'idem_pollinations_1', [scenes[0]['id']])
            generation = service.db.one('SELECT * FROM generations WHERE batch_id=?', (batch['id'],))
            gen_id = generation['id']

            test_png_bytes = png(1024, 576)

            class MockResponse:
                def read(self):
                    return test_png_bytes
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    pass

            worker = Worker(service)
            original_urlopen = urllib.request.urlopen
            try:
                urllib.request.urlopen = lambda req, timeout=90: MockResponse()
                worker.prepare(generation)
            finally:
                urllib.request.urlopen = original_urlopen

            updated_gen = service.db.one('SELECT * FROM generations WHERE id=?', (gen_id,))
            self.assertEqual('succeeded', updated_gen['state'])
            self.assertIsNotNone(updated_gen['asset_id'])
            asset = service.asset(updated_gen['asset_id'])
            self.assertTrue((service.root / asset['path']).exists())


class GroqProviderTests(unittest.TestCase):
    def test_gemini_text_adapter_returns_openai_compatible_content(self):
        import unittest.mock
        provider = GeminiTextProvider('google_test', 'gemini-3.1-flash-lite')
        response = unittest.mock.MagicMock()
        response.read.return_value = json.dumps({
            'candidates': [{'content': {'parts': [{'text': '{"scenes":[]}'}]}, 'finishReason': 'STOP'}]
        }).encode()
        response.__enter__.return_value = response
        with unittest.mock.patch('urllib.request.urlopen', return_value=response) as mocked:
            result = provider._chat_completion({'messages': [{'role': 'user', 'content': 'Analyse this story'}], 'max_tokens': 777})
        request = mocked.call_args.args[0]
        payload = json.loads(request.data)
        self.assertIn('Analyse this story', payload['contents'][0]['parts'][0]['text'])
        self.assertEqual('application/json', payload['generationConfig']['responseMimeType'])
        self.assertEqual(777, payload['generationConfig']['maxOutputTokens'])
        self.assertEqual('{"scenes":[]}', result['choices'][0]['message']['content'])

    def test_groq_provider_requires_api_key(self):
        with self.assertRaises(DomainError):
            GroqProvider('')

    def test_service_settings_accepts_groq_backend(self):
        with tempfile.TemporaryDirectory() as temp:
            service = Service(temp)
            updated = service.save_settings({
                'text_backend': 'groq',
                'groq_api_key': 'gsk_test1234567890',
                'groq_model': 'qwen/qwen3.8-27b'
            })
            self.assertEqual('groq', updated['text_backend'])
            self.assertEqual('gsk_test1234567890', updated['groq_api_key'])
            self.assertEqual('qwen/qwen3.8-27b', updated['groq_model'])

    def test_groq_health_success(self):
        import unittest.mock
        provider = GroqProvider('gsk_valid', 'openai/gpt-oss-120b')
        mock_response = json.dumps({'data': [{'id': 'openai/gpt-oss-120b'}, {'id': 'llama-3.1-8b-instant'}]}).encode()
        with unittest.mock.patch('urllib.request.urlopen') as mock_urlopen:
            mock_cm = unittest.mock.MagicMock()
            mock_cm.read.return_value = mock_response
            mock_cm.__enter__.return_value = mock_cm
            mock_urlopen.return_value = mock_cm
            health = provider.health()
            self.assertTrue(health['ok'])
            self.assertEqual(2, health['models_count'])
            self.assertEqual('openai/gpt-oss-120b', health['selected'])

    def test_groq_retries_on_429_rate_limit(self):
        import unittest.mock
        provider = GroqProvider('gsk_valid')
        error_body = json.dumps({'error': {'message': 'Rate limit reached. Please try again in 0.1s.', 'code': 'rate_limit_exceeded'}}).encode()
        err_429 = urllib.error.HTTPError('https://api.groq.com', 429, 'Too Many Requests', {}, io.BytesIO(error_body))
        success_response = unittest.mock.MagicMock()
        success_response.read.return_value = json.dumps({'choices': [{'message': {'content': '{"ok": true}'}}]}).encode()
        success_response.__enter__.return_value = success_response

        with unittest.mock.patch('urllib.request.urlopen', side_effect=[err_429, success_response]), \
             unittest.mock.patch('time.sleep') as mock_sleep:
            res = provider._chat_completion({'model': 'openai/gpt-oss-120b', 'messages': []})
            self.assertEqual('{"ok": true}', res['choices'][0]['message']['content'])
            self.assertTrue(mock_sleep.called)

    def test_groq_tries_every_key_on_120b_before_stopping(self):
        import unittest.mock
        from imagegen.providers import GroqRateLimitError

        keys = [f'gsk_test_{index}' for index in range(5)]
        provider = GroqProvider(keys, 'openai/gpt-oss-120b')
        requests = []

        def rate_limited(request, timeout):
            requests.append((request.get_header('Authorization'), json.loads(request.data)['model']))
            raise urllib.error.HTTPError(
                request.full_url, 429, 'Too Many Requests', {}, io.BytesIO(b'{"error":"rate limit"}'))

        with unittest.mock.patch('urllib.request.urlopen', side_effect=rate_limited):
            with self.assertRaises(GroqRateLimitError):
                provider._chat_completion({'model': 'openai/gpt-oss-120b', 'messages': []})

        self.assertEqual([f'Bearer {key}' for key in keys], [item[0] for item in requests])
        self.assertEqual(['openai/gpt-oss-120b'] * len(keys), [item[1] for item in requests])

    def test_worker_uses_groq_for_analysis(self):
        import unittest.mock
        with tempfile.TemporaryDirectory() as temp:
            app = Application(temp)
            app.service.save_settings({'unet': 'u', 'clip': 'c', 'vae': 'v', 'text_backend': 'groq', 'story_analyzer_version': 'v2', 'groq_api_key': 'gsk_mock'})
            project = app.service.create_project({'title': 'Story', 'story': 'Ada works in the room. Ada finishes the task.', 'style': 'realism'})
            generation_id = app.dispatch('POST', f'/api/projects/{project["id"]}/analyse', {'target': 2})['generation_id']
            gen = app.service.db.one('SELECT * FROM generations WHERE id=?', (generation_id,))

            mock_payload = {
                'choices': [{
                    'finish_reason': 'stop',
                    'message': {
                        'content': json.dumps({
                            'world': 'Test world',
                            'characters': [{'name': 'Ada', 'description': 'Adult woman, 30 years old', 'wardrobe': {}}],
                            'locations': [{'name': 'Room', 'description': 'A simple room'}],
                            'scenes': [
                                {
                                    'source_id': 0,
                                    'beat': 'First event',
                                    'characters': ['Ada'],
                                    'wardrobe': {},
                                    'location': 'Room',
                                    'location_ref': 'Room',
                                    'time': 'Day',
                                    'shot': 'Medium',
                                    'emotion': 'calm',
                                    'continuity_before': '',
                                    'continuity_after': '',
                                    'visible_people': 1
                                },
                                {
                                    'source_id': 1,
                                    'beat': 'Second event',
                                    'characters': ['Ada'],
                                    'wardrobe': {},
                                    'location': 'Room',
                                    'location_ref': 'Room',
                                    'time': 'Day',
                                    'shot': 'Close-up',
                                    'emotion': 'focused',
                                    'continuity_before': '',
                                    'continuity_after': '',
                                    'visible_people': 1
                                }
                            ]
                        })
                    }
                }]
            }
            with unittest.mock.patch.object(GroqProvider, '_chat_completion', return_value=mock_payload):
                app.worker.prepare(gen)

            project_detail = app.service.detail(project['id'])
            self.assertEqual(2, len(project_detail['scenes']))
            self.assertEqual('Ada', project_detail['characters'][0]['name'])

    def test_groq_retries_on_400_json_validate_failed(self):
        import unittest.mock
        provider = GroqProvider('gsk_valid')
        error_body = json.dumps({
            'error': {
                'message': "Failed to validate JSON. Please adjust your prompt. See 'failed_generation' for more details.",
                'type': 'invalid_request_error',
                'code': 'json_validate_failed',
                'failed_generation': ''
            }
        }).encode()
        err_400 = urllib.error.HTTPError('https://api.groq.com', 400, 'Bad Request', {}, io.BytesIO(error_body))
        success_response = unittest.mock.MagicMock()
        success_response.read.return_value = json.dumps({'choices': [{'message': {'content': '{"world": "Recovered"}'}}]}).encode()
        success_response.__enter__.return_value = success_response

        with unittest.mock.patch('urllib.request.urlopen', side_effect=[err_400, success_response]), \
             unittest.mock.patch('time.sleep') as mock_sleep:
            res = provider._chat_completion({
                'model': 'openai/gpt-oss-120b',
                'messages': [],
                'response_format': {'type': 'json_object'}
            })
            self.assertEqual('{"world": "Recovered"}', res['choices'][0]['message']['content'])
            self.assertTrue(mock_sleep.called)

    def test_groq_parses_markdown_wrapped_json(self):
        import unittest.mock
        provider = GroqProvider('gsk_valid')
        mock_analysis = {
            'world': 'Test world',
            'characters': [{'name': 'Ada', 'description': 'Adult woman, 30 years old', 'wardrobe': {}}],
            'locations': [{'name': 'Room', 'description': 'A simple room'}],
            'scenes': [
                {
                    'source_id': 0,
                    'beat': 'First event',
                    'characters': ['Ada'],
                    'wardrobe': {},
                    'location': 'Room',
                    'location_ref': 'Room',
                    'time': 'Day',
                    'shot': 'Medium',
                    'emotion': 'calm',
                    'continuity_before': '',
                    'continuity_after': '',
                    'visible_people': 1
                }
            ]
        }
        markdown_content = f"Here is your screenplay:\n```json\n{json.dumps(mock_analysis)}\n```\nHope you like it!"
        mock_resp = {
            'choices': [{
                'finish_reason': 'stop',
                'message': {'content': markdown_content}
            }]
        }
        with unittest.mock.patch.object(provider, '_chat_completion', return_value=mock_resp):
            project = {'mode': 'characters', 'style': 'realism', 'idea': '', 'story': 'Event 0.'}
            result = provider._analyse_segments(project, ['Event 0.'], 1)
            self.assertEqual(1, len(result['scenes']))
            self.assertEqual('Ada', result['characters'][0]['name'])

    def test_camera_director_prompt_and_expand_storyboard(self):
        cinema_p = camera_director_prompt('cinema', 'steady')
        self.assertIn('Cinema', cinema_p)
        self.assertIn('Steady', cinema_p)

        portrait_p = camera_director_prompt('portrait', 'fast')
        self.assertIn('Portrait', portrait_p)
        self.assertIn('Fast', portrait_p)

        panorama_p = camera_director_prompt('panorama', 'slow')
        self.assertIn('Panorama', panorama_p)
        self.assertIn('Slow', panorama_p)

        dynamic_p = camera_director_prompt('dynamic', 'steady')
        self.assertIn('Dynamic', dynamic_p)

        base_res = {'scenes': [{'source_quote': 'Story text.', 'shot': 'Initial', 'beat': 'Initial'}]}
        exp_port = expand_storyboard_scenes(copy.deepcopy(base_res), 3, 'portrait')
        self.assertEqual(3, len(exp_port['scenes']))
        self.assertTrue(any('portrait' in s['shot'].lower() or 'close' in s['shot'].lower() for s in exp_port['scenes'][1:]))

        exp_pano = expand_storyboard_scenes(copy.deepcopy(base_res), 3, 'panorama')
        self.assertTrue(any('panoramic' in s['shot'].lower() or 'wide' in s['shot'].lower() for s in exp_pano['scenes'][1:]))

        exp_dyn = expand_storyboard_scenes(copy.deepcopy(base_res), 3, 'dynamic')
        self.assertTrue(any('dynamic' in s['shot'].lower() or 'dutch' in s['shot'].lower() for s in exp_dyn['scenes'][1:]))
