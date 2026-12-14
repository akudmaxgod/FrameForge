"""Model-free structural checks must work for any kind of text and stay silent when nothing is wrong."""
import unittest

from imagegen.script_analysis.checks import check_analysis, MAX_WARNINGS
from imagegen.script_analysis.schemas import Registry, Scene


def registry(characters=(), locations=()):
    return Registry.model_validate({
        'title': 'T', 'logline': 'L', 'genre': 'G',
        'characters': [{'id': f'ch_{i}', 'name': name, 'aliases': [], 'role': role,
                        'description': 'd', 'arc': 'a'} for i, (name, role) in enumerate(characters, 1)],
        'locations': [{'id': f'loc_{i}', 'name': name, 'int_ext': 'EXT', 'description': 'd'}
                      for i, name in enumerate(locations, 1)],
        'props': []})


def scene(index, location='', cast=(), summary=None, duration=5):
    return Scene(index=index, heading='h', location_id=location, time_of_day='день',
                 character_ids=list(cast), summary=summary or f'Событие номер {index}', mood='m',
                 duration_sec=duration)


class AnalysisChecksTests(unittest.TestCase):
    def test_clean_narrative_gives_no_warnings(self):
        reg = registry([('Джон', 'protagonist')], ['Двор', 'Лес'])
        scenes = [scene(0, 'loc_1', ['ch_1']), scene(1, 'loc_1', ['ch_1']), scene(2, 'loc_2', ['ch_1'])]
        self.assertEqual(check_analysis(reg, scenes, script_length=900), [])

    def test_essay_without_places_or_heroes_stays_silent(self):
        reg = registry()
        scenes = [scene(i) for i in range(4)]
        self.assertEqual(check_analysis(reg, scenes, script_length=3000), [])

    def test_scenes_without_place_are_reported_only_when_the_text_has_places(self):
        reg = registry([('Джон', 'protagonist')], ['Двор'])
        scenes = [scene(0, 'loc_1', ['ch_1']), scene(1, '', ['ch_1']), scene(2, '', ['ch_1'])]
        findings = check_analysis(reg, scenes)
        self.assertTrue(any('сцены без места: 2, 3' in f for f in findings), findings)

    def test_isolated_place_jump_between_same_place_scenes_is_reported(self):
        reg = registry([('Джон', 'protagonist')], ['Двор', 'Дорога'])
        scenes = [scene(0, 'loc_1', ['ch_1']), scene(1, 'loc_2', ['ch_1']), scene(2, 'loc_1', ['ch_1'])]
        findings = check_analysis(reg, scenes)
        self.assertTrue(any('сцена 2' in f and 'ложный переход' in f for f in findings), findings)

    def test_real_move_with_a_different_cast_is_not_reported(self):
        reg = registry([('Джон', 'protagonist'), ('Арья', 'supporting')], ['Двор', 'Дорога'])
        scenes = [scene(0, 'loc_1', ['ch_1']), scene(1, 'loc_2', ['ch_2']), scene(2, 'loc_1', ['ch_1'])]
        self.assertEqual(check_analysis(reg, scenes), [])

    def test_nested_place_names_are_flagged_even_with_different_word_endings(self):
        for names in (['Винтерфелл', 'Двор Винтерфелла'], ['Castle', 'Castle courtyard'],
                      ['Кухня', 'Кухня Анны']):
            reg = registry([], names)
            findings = check_analysis(reg, [scene(0, 'loc_1'), scene(1, 'loc_2')])
            self.assertTrue(any('похожи' in f for f in findings), (names, findings))

    def test_different_places_are_not_flagged_as_duplicates(self):
        reg = registry([], ['Двор', 'Лес', 'Харренхолл', 'Дорога'])
        scenes = [scene(i, f'loc_{i + 1}') for i in range(4)]
        self.assertEqual(check_analysis(reg, scenes), [])

    def test_unused_main_character_is_reported(self):
        reg = registry([('Джон', 'protagonist'), ('Прохожий', 'minor')], ['Двор'])
        findings = check_analysis(reg, [scene(0, 'loc_1')])
        self.assertTrue(any('«Джон»' in f for f in findings), findings)
        self.assertFalse(any('Прохожий' in f for f in findings), findings)

    def test_named_character_missing_from_the_cast_is_reported(self):
        reg = registry([('Джон', 'protagonist')], ['Двор'])
        scenes = [scene(0, 'loc_1', [], summary='Джон поднимает меч.')]
        findings = check_analysis(reg, scenes)
        self.assertTrue(any('никого нет' in f for f in findings), findings)

    def test_repeated_summary_and_oversized_scenes_are_reported(self):
        reg = registry()
        scenes = [scene(0, summary='То же самое.'), scene(1, summary='То же самое.')]
        findings = check_analysis(reg, scenes, script_length=40000)
        self.assertTrue(any('повторяют' in f for f in findings), findings)
        self.assertTrue(any('слишком крупные' in f for f in findings), findings)

    def test_missing_durations_are_reported(self):
        reg = registry()
        scenes = [scene(i, duration=0) for i in range(4)]
        findings = check_analysis(reg, scenes)
        self.assertTrue(any('длительность' in f for f in findings), findings)

    def test_number_of_warnings_is_capped(self):
        reg = registry([(f'Герой{i}', 'protagonist') for i in range(30)], [f'Место{i}' for i in range(30)])
        scenes = [scene(i, '', []) for i in range(40)]
        findings = check_analysis(reg, scenes, script_length=900000)
        self.assertLessEqual(len(findings), MAX_WARNINGS + 1)


if __name__ == '__main__':
    unittest.main()
