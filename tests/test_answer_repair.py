import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from imagegen.script_analysis.analyzer import Analyzer
from imagegen.script_analysis.cache import DiskCache, script_key
from imagegen.script_analysis.client import JsonClient
from imagegen.script_analysis.errors import AnalysisError, ResponseError
from imagegen.script_analysis.repair import repaired
from imagegen.script_analysis.schemas import Breakdown, Registry
from imagegen.script_analysis.stats import Stats

STORY = 'Мария подходит к старой пристани.'
MESSAGES = [{'role': 'user', 'content': STORY}]
SPOILED = {
    'title': 'Пристань', 'logline': None, 'genre': 'История',
    'characters': [
        {'id': 'ch_1', 'name': 'Мария', 'aliases': None, 'role': 'Main', 'description': 'Женщина.', 'arc': None, 'entity_type': 'person', 'identity_scope': 'individual', 'age': 30},
        {'id': 'ch_Старик', 'name': 'Старик', 'aliases': 'Рыбак', 'role': 'mentioned', 'description': 'Рыбак.'},
        {'id': 'ch_3', 'name': ''}],
    'locations': [{'id': 'loc-1', 'name': 'Пристань', 'int_ext': 'EXT.', 'description': 'Доски.', 'mood': 'тихо'}],
    'props': [{'id': 'pr_1', 'name': 'Лодка', 'importance': 3, 'aliases': []}]}
SCENES = {'scenes': [{'index': 0, 'heading': 'EXT. ПРИСТАНЬ', 'location_id': 'loc_1', 'time_of_day': None, 'character_ids': ['ch_1'],
                      'summary': STORY, 'mood': 'тихо', 'duration_sec': 3.5}]}


def sdk(*answers):
    tokens = dict(prompt_tokens=100, completion_tokens=50, prompt_cache_hit_tokens=0, prompt_cache_miss_tokens=100, total_tokens=150)
    usage = SimpleNamespace(**tokens, model_dump=lambda: tokens)
    create = Mock(side_effect=[SimpleNamespace(usage=usage, choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content=json.dumps(a, ensure_ascii=False)))]) for a in answers])
    return SimpleNamespace(api_key='test-key', max_retries=0, close=lambda: None, chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


class AnswerRepairTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory(); self.addCleanup(self.root.cleanup)
        self.folder = Path(self.root.name)

    def test_small_slips_do_not_lose_the_registry(self):
        found = repaired(SPOILED, Registry)
        self.assertEqual([(c.id, c.name, c.role, c.aliases) for c in found.characters], [('ch_1', 'Мария', 'protagonist', []), ('ch_2', 'Старик', 'minor', ['Рыбак'])])
        self.assertEqual((found.characters[0].entity_type, found.characters[0].arc), ('unknown', ''))
        self.assertEqual((found.locations[0].id, found.locations[0].int_ext, found.props[0].importance), ('loc_1', 'EXT', '3'))

    def test_a_lost_part_is_still_refused(self):
        self.assertIsNone(repaired({'title': 'Пристань', 'characters': []}, Registry))
        self.assertIsNone(repaired({'scenes': []}, Breakdown))
        self.assertIsNone(repaired({'scenes': [{'index': 0}]}, Breakdown))
        self.assertIsNone(repaired([], Registry))
        client = JsonClient(sdk({'title': 'Пристань'}), failed_dir=self.folder)
        with self.assertRaises(ResponseError):
            client.ask_json(MESSAGES, Registry, Stats(), phase='A', script_hash='x')
        self.assertEqual(len(list(self.folder.glob('x.A.*.failed.json'))), 1)

    def test_the_client_repairs_and_names_only_the_kind_of_the_slip(self):
        with self.assertLogs('imagegen.script_analysis.client', 'WARNING') as logs:
            found = JsonClient(sdk(SPOILED), failed_dir=self.folder).ask_json(MESSAGES, Registry, Stats(), phase='A', script_hash='x')
        self.assertEqual(len(found.characters), 2)
        self.assertIn('characters.*.age:extra_forbidden', logs.output[0])
        self.assertNotIn('Рыбак', logs.output[0])

    def test_a_refused_answer_already_paid_for_is_read_before_asking_again(self):
        cache = DiskCache(self.folder / 'cache')
        failures = cache.directory.parent / 'failures'
        failures.mkdir(parents=True)
        key = script_key(STORY)
        cache.save_checkpoint(key, {'pending': 'A'})
        (failures / f'{key}.A.1.failed.json').write_text(json.dumps({'phase': 'A', 'reason': '', 'raw': json.dumps(SPOILED)}), encoding='utf-8')
        service, approve = sdk(SCENES), Mock(return_value=False)
        result = Analyzer(JsonClient(service, failed_dir=failures), cache).analyze(STORY, approve_retry=approve)
        self.assertEqual(service.chat.completions.create.call_count, 1)      # the scenes only
        approve.assert_not_called()
        self.assertEqual([c.name for c in result.registry.characters], ['Мария', 'Старик'])
        self.assertGreater(result.stats.cost_usd, 0)

    def test_a_row_of_families_the_story_never_speaks_of_is_left_out(self):
        from imagegen.script_analysis.repair import without_noise
        from imagegen.script_analysis.schemas import Registry
        person = lambda i, name: {'id': f'ch_{i}', 'name': name, 'aliases': [], 'role': 'minor', 'description': '', 'arc': ''}
        names = ['Дон Рид', 'Семья Дона', 'Семья Томаса', 'Семья сторожа', 'Семья Барри', 'Семья Старков']
        registry = Registry.model_validate({'title': '', 'logline': '', 'genre': '', 'locations': [], 'props': [], 'characters': [person(i, n) for i, n in enumerate(names)]})
        script = 'Дон чесался. Томас болел, сторож писал дневник. Барри хочет отправить семью в Канаду. Семья Старков правила Севером.'
        self.assertEqual([c.name for c in without_noise(registry, script).characters], ['Дон Рид', 'Семья Барри', 'Семья Старков'])
        few = registry.model_copy(update={'characters': registry.characters[:3]})
        self.assertIs(without_noise(few, script), few)

    def test_a_cut_off_answer_still_asks_the_user(self):
        cache = DiskCache(self.folder / 'cache')
        failures = cache.directory.parent / 'failures'
        failures.mkdir(parents=True)
        key = script_key(STORY)
        cache.save_checkpoint(key, {'pending': 'A'})
        (failures / f'{key}.A.1.failed.json').write_text(json.dumps({'raw': json.dumps(SPOILED)[:200]}), encoding='utf-8')
        service = sdk(SPOILED, SCENES)
        with self.assertRaises(AnalysisError):
            Analyzer(JsonClient(service, failed_dir=failures), cache).analyze(STORY, approve_retry=lambda *_: False)
        service.chat.completions.create.assert_not_called()


if __name__ == '__main__':
    unittest.main()
