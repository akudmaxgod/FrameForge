import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from imagegen.db import dump, now, uid
from imagegen.episode_continuity import prepare
from imagegen.scene_continuity import check_episode_manifest, optional_reference
from imagegen.service import Service


FRAGMENTS = (
    'In 1742, Mara meets Oren in the North Harbour.',
    'His escort forced the prisoner to the gate.',
    'Mara studies the decision.',
    'Her choice feels like a way out of a burning classroom.',
    'Oren reported that Mara took the tower.',
    'An heirloom can outlast an owner.',
    'If three brass keys vanished, rumours would spread.',
    'Mara found three brass keys.',
    'She broke the keys.',
    'If the keys were intact, Oren would sell them.',
    'Meanwhile, in the industrial era, Ivo found two silver seals.',
    'Back to Mara, the keys remained by her side.',
    'Mara gave the keys to Oren.',
)


class EpisodeContinuityTests(unittest.TestCase):
    def setUp(self):
        self.root = TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.service = Service(Path(self.root.name))
        self.story = ' '.join(FRAGMENTS)
        self.project = self.service.create_project({
            'title': 'Harbour', 'story': self.story, 'mode': 'illustration',
            'style': 'ink illustration', 'world': 'historical fiction',
        })
        episode = {'source_start': 0, 'source_end': len(self.story), 'source_quote': self.story}
        metadata = {'diagnostics': {'storyboard': {'semantic_episodes': [episode]}}}
        with self.service.db.transaction() as db:
            db.execute('UPDATE projects SET analysis_metadata=? WHERE id=?',
                       (dump(metadata), self.project['id']))
            for index, (name, description) in enumerate(
                    [('Mara', 'A woman'), ('Oren', 'A man'), ('Ivo', 'A man')], 1):
                db.execute('''INSERT INTO characters(id,project_id,name,description,wardrobe,references_json,locked)
                              VALUES(?,?,?,?,?,?,?)''',
                           (str(index), self.project['id'], name, description, '{}', '{}', 0))
            self.ids = []
            offset = 0
            for position, quote in enumerate(FRAGMENTS, 1):
                sid = uid()
                self.ids.append(sid)
                data = {'source_start': offset, 'source_end': offset + len(quote), 'source_quote': quote,
                        'beat': quote, 'characters': [], 'analysis_authority': 'deepseek-v2',
                        'props': [], 'storyboard_frame': {'semantic_episode': 1, 'position': position,
                            'interpretation_status': 'source_bound_draft'}}
                db.execute('INSERT INTO scenes(id,project_id,position,current_revision) VALUES(?,?,?,1)',
                           (sid, self.project['id'], position))
                db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (sid, 1, dump(data), now()))
                offset += len(quote) + 1

    def manifest(self, *, compact=True):
        return self.service.project_prompts(self.project['id'], compact_completed=compact,
                                            automatic_continuity=True)

    def facts(self):
        result = self.service.detail(self.project['id'], for_prompts=True)
        return [prepare(result, result['scenes'])[sid] for sid in self.ids]

    def test_source_roles_comparison_and_period(self):
        facts = self.facts()
        self.assertEqual([p['name'] for p in facts[1]['participants']], ['Oren'])
        self.assertEqual([p['name'] for p in facts[3]['participants']], ['Mara'])
        self.assertEqual(facts[4]['mentioned'], ['Mara'])
        self.assertEqual([p['name'] for p in facts[4]['participants']], ['Oren'])
        self.assertIn('industrial era', facts[10]['era']['name'])
        scenes = self.manifest()['scenes']
        self.assertNotIn('burning classroom', scenes[3]['flow_prompt'])
        self.assertNotIn('took the tower', scenes[4]['flow_prompt'])
        self.assertFalse(any('continuity_previous' in item for item in scenes))

    def test_captivity_does_not_imply_a_prison_cell(self):
        from imagegen.episode_continuity import direction
        facts = self.facts()[3]
        linked = {**facts, 'place': ('the established place of captivity', facts['source'])}
        lines, error = direction({'episode_continuity': linked, 'characters': ['Mara']})
        prompt = '\n'.join(lines)
        self.assertIsNone(error)
        self.assertNotIn('Physical setting: the established place of captivity', prompt)
        self.assertIn('show a cell, bars, or restraints only if the source establishes them', prompt)

    def test_fantasy_world_carries_to_abstract_beats_but_allows_explicit_era(self):
        world = 'Fantasy kingdom with hand-forged armour'
        detail = self.service.detail(self.project['id'], for_prompts=True)
        fantasy = {**detail, 'world': world}
        fantasy['story'] = fantasy['story'].replace('North Harbour', 'Armour Market')
        story = fantasy['story']
        fantasy['analysis_metadata'] = {'diagnostics': {'storyboard': {'semantic_episodes': [
            {'source_start': 0, 'source_end': len(story), 'source_quote': story},
        ]}}}
        scenes = []
        offset = 0
        for item, quote in zip(detail['scenes'], story.split('. ')):
            quote = quote if quote.endswith('.') else quote + '.'
            scenes.append({**item, 'data': {**item['data'], 'source_quote': quote,
                          'source_start': offset, 'source_end': offset + len(quote)}})
            offset += len(quote) + 1
        facts = prepare(fantasy, scenes)
        from imagegen.episode_continuity import project_data
        from imagegen.generation_scene import compile_wire
        beat = project_data(scenes[5]['data'], facts[scenes[5]['id']])
        wire = compile_wire(fantasy, beat)
        self.assertIn(world, wire['prompt'])
        self.assertIn('Exclude trains, trams', wire['prompt'])
        self.assertIn('industrial era', facts[scenes[10]['id']]['era']['name'])
        self.assertNotIn('preindustrial', facts[scenes[10]['id']]['era']['name'])

    def test_source_object_state_quantity_owner_and_return(self):
        facts = self.facts()
        before, acquired, damaged, hypothetical, later, returned, transferred = (
            facts[i]['artifact'] for i in (5, 7, 8, 9, 10, 11, 12))
        self.assertEqual((before['count'], before['owner']), (3, None))
        self.assertEqual((acquired['count'], acquired['owner']), (3, 'Mara'))
        self.assertEqual(damaged['state'], 'damaged')
        self.assertEqual(hypothetical['state'], 'damaged')
        self.assertEqual((later['count'], later['owner']), (2, 'Ivo'))
        self.assertEqual(returned['id'], damaged['id'])
        self.assertEqual((transferred['id'], transferred['owner']), (damaged['id'], 'Oren'))
        self.assertNotEqual(facts[5]['composition'], facts[6]['composition'])

    def test_local_check_cache_invalidation_and_manual_precedence(self):
        manifest = self.manifest()
        target = self.service.scene(self.ids[5])
        item = manifest['scenes'][5]
        self.assertIsNone(check_episode_manifest(self.service, target, item['flow_prompt'], []))
        self.assertTrue(check_episode_manifest(self.service, target, item['flow_prompt'] + ' Extra action.', []))
        self.assertTrue(check_episode_manifest(self.service, target, item['flow_prompt'], ['unrelated']))
        with self.service.db.transaction() as db:
            data = {**target['data'], 'composition': 'Overhead. Show two brass keys.'}
            db.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (target['id'], 2, dump(data), now()))
            db.execute('UPDATE scenes SET current_revision=2 WHERE id=?', (target['id'],))
        edited = self.manifest()['scenes']
        self.assertEqual(edited[5]['revision'], 2)
        self.assertIn('Overhead. Show two brass keys.', edited[5]['flow_prompt'])
        self.assertFalse(edited[5]['ready_for_flow'])
        self.assertTrue(edited[6]['ready_for_flow'])
        self.assertEqual(self.service.scene(target['id'])['data']['composition'], 'Overhead. Show two brass keys.')


    def test_pinned_reference_revision_rebuilds_manifest_and_requires_file(self):
        pid = self.project['id']
        target = self.service.scene(self.ids[2])

        def replace_portrait(asset_id):
            path = f'{asset_id}.png'
            (Path(self.root.name) / path).write_bytes(b'offline portrait')
            with self.service.db.transaction() as db:
                generation_id = self.service.insert_generation(
                    db, pid, 'casting', {}, character_id='1', character_revision=1)
                db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)',
                           (asset_id, pid, generation_id, path, asset_id, 512, 512, 16))
                db.execute('UPDATE characters SET locked=1,references_json=? WHERE id=?',
                           (dump({'portrait': asset_id}), '1'))

        with self.service.db.transaction() as db:
            db.execute("UPDATE projects SET mode='dynamic' WHERE id=?", (pid,))
        replace_portrait('original')
        first = self.manifest()['scenes'][2]
        self.assertEqual(first['continuity_contract']['reference_asset_ids'], ['original'])
        self.assertIsNone(check_episode_manifest(self.service, target, first['flow_prompt'], None))

        replace_portrait('revised')
        revised = self.manifest()['scenes'][2]
        self.assertEqual(revised['continuity_contract']['reference_asset_ids'], ['revised'])
        self.assertNotEqual(first['continuity_contract']['prompt_hash'], revised['continuity_contract']['prompt_hash'])
        self.assertIsNotNone(check_episode_manifest(self.service, target, first['flow_prompt'], ['original']))
        self.assertIsNone(check_episode_manifest(self.service, target, revised['flow_prompt'], ['revised']))
        (Path(self.root.name) / 'revised.png').unlink()
        self.assertIsNotNone(check_episode_manifest(self.service, target, revised['flow_prompt'], ['revised']))

    def test_first_progress_update_for_existing_project_reuses_prepared_facts(self):
        from unittest.mock import patch

        pid = self.project['id']
        with self.service.db.transaction() as db:
            db.execute('DELETE FROM flow_manifest_revisions WHERE project_id=?', (pid,))
        initial = self.manifest()
        with self.service.db.transaction() as db:
            self.service.insert_generation(db, pid, 'scene', {}, scene_id=self.ids[0], scene_revision=1)
        with patch('imagegen.episode_continuity.prepare', side_effect=AssertionError('Facts were rebuilt')):
            updated = self.manifest()
        self.assertEqual(initial, updated)


    def test_ready_previous_attachment_is_optional_and_revision_bound(self):
        origin, target = (self.service.scene(self.ids[i]) for i in (5, 6))
        manifest = self.manifest()
        item = manifest['scenes'][6]
        project_id = self.project['id']
        self.assertEqual(optional_reference(self.service, project_id, target['id'], '1')['status'], 'unavailable')
        self.assertIsNone(check_episode_manifest(self.service, target, item['flow_prompt'], []))
        from imagegen.domain import fingerprint
        from imagegen.episode_continuity import reference_key
        key = reference_key(self.service.flow_continuity_item(origin), origin['data'])
        (Path(self.root.name) / 'previous.png').write_bytes(b'offline test asset')
        with self.service.db.transaction() as db:
            generation_id = self.service.insert_generation(db, project_id, 'scene',
                {'flow_episode_anchor': fingerprint(key)}, scene_id=origin['id'], scene_revision=1)
            db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)',
                       ('previous', project_id, generation_id, 'previous.png', 'hash', 1024, 576, 18))
            db.execute("UPDATE generations SET state='succeeded',asset_id=? WHERE id=?", ('previous', generation_id))
            db.execute('UPDATE scenes SET active_generation_id=? WHERE id=?', (generation_id, origin['id']))
        result = optional_reference(self.service, project_id, target['id'], '1')
        self.assertEqual(result['reference']['asset_id'], 'previous')
        self.assertEqual(result['status'], 'ready')
        self.assertIsNone(check_episode_manifest(self.service, target, result['prefix'] + item['flow_prompt'], ['previous']))
        self.assertIsNone(check_episode_manifest(self.service, target, item['flow_prompt'], []))
        updated = self.manifest()['scenes']
        self.assertTrue(updated[5]['has_image'])
        self.assertEqual(updated[6]['continuity_contract']['reference_asset_ids'], ['previous'])
        self.assertNotIn('continuity_previous', updated[6])
        with self.service.db.transaction() as db:
            db.execute('UPDATE scenes SET active_generation_id=NULL WHERE id=?', (origin['id'],))
        self.assertTrue(check_episode_manifest(self.service, target, result['prefix'] + item['flow_prompt'], ['previous']))


    def test_concurrent_late_upload_and_replay_share_the_same_asset(self):
        from concurrent.futures import ThreadPoolExecutor
        from io import BytesIO
        from threading import Barrier
        from PIL import Image

        sid = self.ids[0]
        raw = BytesIO()
        Image.new('RGB', (1024, 576), 'indigo').save(raw, format='PNG')
        image = raw.getvalue()
        barrier = Barrier(2)

        def upload():
            return self.service.upload_scene_image(sid, image, expected_revision=1,
                image_validator=lambda *_: barrier.wait(timeout=10))

        with ThreadPoolExecutor(max_workers=2) as workers:
            first, second = workers.submit(upload), workers.submit(upload)
            self.assertEqual(first.result(), second.result())
        rows = self.service.db.all('SELECT asset_id FROM generations WHERE scene_id=?', (sid,))
        self.assertEqual(len(rows), 1)


if __name__ == '__main__':
    unittest.main()
