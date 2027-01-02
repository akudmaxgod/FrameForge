import unittest

from imagegen.domain import compile_flow_prompt
from imagegen.script_analysis import frame_cast
from imagegen.script_analysis.frame_cast import ACTIONS, NO_ACTIONS, PROMPT
from imagegen.story_era import of_story, told

TRUE = {'world': 'документальный детектив, историческое расследование: врач предложил НКВД испытывать яды на людях', 'story': ''}


class StoryEraTests(unittest.TestCase):
    def test_a_genre_or_the_sample_is_not_a_country(self):
        for word in ('документальная история', 'документальное расследование', 'историческая драма', 'документальный', 'страна, годы', 'страна и эпоха', ''):
            self.assertEqual(told(word), '', word)
        for word in ('СССР, 1940-е', 'Вестерос, средневековое фэнтези', 'средневековое фэнтези', 'Древний Рим', 'квартира Майрановского, СССР, 1990-е', 'Англия'):
            self.assertEqual(told(word), word)

    def test_every_question_explains_the_field_and_gives_no_world_to_copy(self):
        for more in (ACTIONS, NO_ACTIONS):
            self.assertNotIn('фэнтези', PROMPT + more)
            self.assertIn('e — страна', PROMPT + more)

    def test_a_true_story_never_becomes_fantasy(self):
        self.assertEqual(of_story('средневековое фэнтези', TRUE), 'СССР')
        self.assertEqual(of_story('документальная история', TRUE), 'СССР')
        self.assertEqual(of_story('Москва, СССР, 1940-е', TRUE), 'Москва, СССР, 1940-е')
        self.assertEqual(of_story('', TRUE), '')
        self.assertEqual(of_story('средневековое фэнтези', {'world': 'Вестерос, мир фэнтези'}), 'средневековое фэнтези')
        self.assertEqual(of_story('средневековое фэнтези', {}), 'средневековое фэнтези')
        self.assertEqual(of_story('документальная история', {'world': 'документальная история об Англии'}), '')

    def test_the_prompt_of_a_saved_frame_loses_the_wrong_world(self):
        scene = {'beat': 'Он отшатнулся от иглы.', 'frame_cast': {'era': 'средневековое фэнтези',
                 'show': 'Больной заключённый в средневековом фэнтези отшатывается от иглы с криком'}}
        prompt = compile_flow_prompt({**TRUE, 'style': 'cinematic'}, scene)
        self.assertNotIn('фэнтези', prompt)
        self.assertIn('Больной заключённый отшатывается от иглы', prompt)
        self.assertIn('World and time: СССР', prompt)
        self.assertNotIn('never in Cyrillic', prompt)


if __name__ == '__main__':
    unittest.main()
