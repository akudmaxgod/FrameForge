import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from imagegen.domain import compile_flow_prompt
from imagegen.prompt_import import _with_style
from imagegen.service import Service
from imagegen.visual_style import SURVIVAL_FLOW_STYLE, SURVIVAL_GROUNDING, SURVIVAL_PORTRAIT, is_film_style, is_survival_style

STATIC = Path(__file__).resolve().parents[1] / 'imagegen/static'


def preset():
    text = (STATIC / 'ui-config.mjs').read_text(encoding='utf-8')
    block = text[text.index("id: 'survival-horror'"):]
    return re.search(r"prompt: '([^']+)'", block).group(1), re.search(r"image: '([^']+)'", block).group(1)


class SurvivalStyleTest(unittest.TestCase):
    def test_preset_is_recognised_and_has_its_picture(self):
        prompt, image = preset()
        self.assertTrue(is_survival_style(prompt))
        self.assertFalse(is_film_style(prompt))
        self.assertTrue((STATIC / image.lstrip('/')).is_file())

    def test_it_is_a_game_picture_also_in_an_older_project(self):
        from imagegen.visual_style import SURVIVAL_FORMER, fresh_look, photo_look
        for style in (preset()[0], SURVIVAL_FORMER + ', lifelike cinematic rendering.'):
            self.assertTrue(is_survival_style(style))
            for text in (*photo_look(style), fresh_look(style), SURVIVAL_PORTRAIT):
                self.assertRegex(text, 'video game')
                self.assertNotRegex(text.casefold(), 'photoreal|film still|lifelike|film grain')

    def test_no_game_or_company_name_goes_to_flow(self):
        for text in (preset()[0], SURVIVAL_FLOW_STYLE, SURVIVAL_PORTRAIT):
            self.assertNotRegex(text.casefold(), r'resident evil|capcom|umbrella|raccoon')

    def test_scene_carries_the_whole_look_of_a_game(self):
        project = {'style': preset()[0], 'mode': 'objects', 'characters': [], 'locations': []}
        prompt = compile_flow_prompt(project, {'beat': 'A flashlight lies on the floor of an empty corridor.', 'visible_people': False})
        self.assertIn(SURVIVAL_FLOW_STYLE, prompt)
        self.assertIn(SURVIVAL_GROUNDING, prompt)
        self.assertNotIn('illustration', prompt)

    def test_signs_are_english_unless_the_story_is_in_russia(self):
        for era, english in (('США, 1998 год', True), ('Восточная Европа, 1950-е', True), ('', True), ('Россия, 1990-е', False), ('СССР, 1950-е', False)):
            with self.subTest(era=era):
                prompt = compile_flow_prompt({'style': preset()[0], 'mode': 'dynamic', 'characters': [], 'locations': []},
                                             {'beat': 'Вывеска больницы.', 'visible_people': False, 'frame_cast': {'era': era, 'show': 'Вывеска больницы'}})
                self.assertEqual('never in Cyrillic' in prompt, english)

    def test_imported_prompt_keeps_the_main_look_when_the_full_text_does_not_fit(self):
        self.assertIn('one motivated light', _with_style('word ' * 600, preset()[0]))

    def test_crowded_frame_gets_the_short_wording(self):
        from imagegen.flow_prompt_budget import SURVIVAL_COMPACT, pack
        packed = pack(SURVIVAL_FLOW_STYLE + '\n' + 'source fact. ' * 230)
        self.assertIn(SURVIVAL_COMPACT, packed)
        self.assertEqual(packed.count('source fact.'), 230)
        self.assertLess(len(SURVIVAL_COMPACT), 600)

    def portrait(self, name, description, style=None, mode='dynamic'):
        with TemporaryDirectory() as root:
            return Service(Path(root)).casting_snapshot(
                {'id': 'p', 'mode': mode, 'style': style or preset()[0], 'cast_bible': {}},
                {'id': 'c', 'name': name, 'description': description, 'entity_type': 'human'})['prompt']

    def test_named_game_hero_keeps_the_known_look(self):
        prompt = self.portrait('Капитан Рейнджер', 'мужчина 30 лет, в красной куртке')
        self.assertIn('Character name: Капитан Рейнджер.', prompt)
        self.assertIn('established video game hero', prompt)
        self.assertIn('Never copy an actor', prompt)
        self.assertNotIn('Create a new original appearance', prompt)
        self.assertIn('мужчина 30 лет, в красной куртке', prompt)

    def test_age_written_in_words_is_understood(self):
        from imagegen.domain import age_constraint
        for text, age in (('Мужчина двадцати одного года, молодой полицейский', 21), ('Женщина двадцати четырёх лет', 24), ('мальчик семи лет', 7),
                          ('Старик, ему семьдесят два года', 72), ('врач шестидесяти лет', 60)):
            self.assertEqual(age_constraint(text)['minimum'], age, text)
        for text in ('Он прослужил после двадцати лет', 'Провёл двадцать лет в тюрьме', 'Вернулся двадцать лет спустя'):
            self.assertIsNone(age_constraint(text), text)

    def test_bare_name_is_enough_for_a_known_hero(self):
        prompt = self.portrait('Капитан Рейнджер', 'мужчина, полицейский')
        self.assertNotIn('STRICT AGE REQUIREMENT', prompt)
        self.assertIn('signature outfit of the known game hero', prompt)
        self.assertNotIn('simple casual top', prompt)
        self.assertIn('30–55', self.portrait('Капитан Рейнджер', 'мужчина, полицейский', style='Cinematic photorealism, natural light'))

    def test_other_styles_still_invent_the_face(self):
        prompt = self.portrait('Капитан Рейнджер', 'мужчина 30 лет', style='Cinematic photorealism, natural light')
        self.assertIn('Create a new original appearance', prompt)
        self.assertNotIn('video game hero', prompt)

    def test_a_disguise_of_the_plot_is_not_the_look_of_the_hero(self):
        from imagegen.portrait_contract import portrait_description
        text = portrait_description('Мужчина, близнец Анны, носит красный мундир. Надевает её платья, говорит её голосом. Управляет островом.')
        self.assertIn('красный мундир', text)
        self.assertNotIn('плать', text)
        self.assertNotIn('переод', portrait_description('Мужчина, вор. Переодевается в форму стражника.'))
        self.assertIn('очки', portrait_description('Старик. Надевает круглые очки.'))

    def test_portrait_face_is_lit(self):
        with TemporaryDirectory() as root:
            service = Service(Path(root))
            project = {'id': 'p', 'mode': 'dynamic', 'style': preset()[0], 'cast_bible': {}}
            person = {'id': 'c', 'name': 'Анна', 'description': 'женщина 30 лет, короткие тёмные волосы', 'entity_type': 'human'}
            prompt = service.casting_snapshot(project, person)['prompt']
        self.assertIn(SURVIVAL_PORTRAIT, prompt)
        self.assertNotIn('sinks into deep shadow', prompt)


if __name__ == '__main__':
    unittest.main()
