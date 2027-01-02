import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from imagegen.domain import compile_flow_prompt
from imagegen.flow_prompt_budget import SACRED_COMPACT, pack
from imagegen.service import Service
from imagegen.visual_style import (SACRED_FLOW_STYLE, SACRED_GROUNDING, SACRED_PORTRAIT, SACRED_THING, fresh_look,
                                   is_film_style, is_gritty_style, is_sacred_style, is_survival_style)

STATIC = Path(__file__).resolve().parents[1] / 'imagegen/static'


def preset():
    text = (STATIC / 'ui-config.mjs').read_text(encoding='utf-8')
    block = text[text.index("id: 'dark-sacred'"):]
    return re.search(r"prompt: '([^']+)'", block).group(1), re.search(r"image: '([^']+)'", block).group(1)


class SacredStyleTest(unittest.TestCase):
    def test_preset_is_recognised_and_has_its_picture(self):
        prompt, image = preset()
        self.assertTrue(is_sacred_style(prompt))
        self.assertFalse(is_film_style(prompt) or is_survival_style(prompt) or is_gritty_style(prompt))
        self.assertTrue((STATIC / image.lstrip('/')).is_file())

    def frame(self, beat, people=()):
        return compile_flow_prompt({'style': preset()[0], 'mode': 'dynamic', 'characters': list(people), 'locations': []},
                                   {'beat': beat, 'visible_people': bool(people), 'characters': [p['name'] for p in people]}, list(people))

    def test_frame_is_one_painting_and_not_a_photograph(self):
        monk = {'id': 'm', 'name': 'Иона', 'description': 'Монах 50 лет', 'entity_type': 'human', 'locked': True}
        for prompt in (self.frame('Чаша стоит на алтаре.'), self.frame('Иона держит свечу.', [monk])):
            self.assertIn(SACRED_FLOW_STYLE, prompt)
            self.assertIn(SACRED_GROUNDING, prompt)
            self.assertNotRegex(prompt, 'Photorealistic|film still|digital art style|cinematic photography')

    def test_crowded_frame_gets_the_short_wording(self):
        packed = pack(SACRED_FLOW_STYLE + '\n' + 'source fact. ' * 230)
        self.assertIn(SACRED_COMPACT, packed)
        self.assertLess(len(SACRED_COMPACT), 600)

    def test_portrait_is_readable_and_a_place_brings_no_people(self):
        with TemporaryDirectory() as root:
            prompt = Service(Path(root)).casting_snapshot(
                {'id': 'p', 'mode': 'dynamic', 'style': preset()[0], 'cast_bible': {}},
                {'id': 'c', 'name': 'Иона', 'description': 'монах 50 лет', 'entity_type': 'human'})['prompt']
        self.assertIn(SACRED_PORTRAIT, prompt)
        self.assertEqual(fresh_look(preset()[0]), SACRED_THING)
        self.assertNotRegex(SACRED_THING, r'face|figure|people|angel|demon')


if __name__ == '__main__':
    unittest.main()
