import re
import unittest
from pathlib import Path

from imagegen.domain import compile_flow_prompt
from imagegen.visual_style import FILM_FLOW_STYLE, FILM_GROUNDING, is_film_style

ROOT = Path(__file__).resolve().parents[1]


def preset_prompt():
    text = (ROOT / 'imagegen/static/ui-config.mjs').read_text(encoding='utf-8')
    block = text[text.index("id: 'soviet-film'"):]
    return re.search(r"prompt: '([^']+)'", block).group(1)


class FilmStyleTest(unittest.TestCase):
    def test_preset_is_recognised(self):
        self.assertTrue(is_film_style(preset_prompt()))
        self.assertFalse(is_film_style('Cinematic photorealism, natural light'))

    def test_scene_prompt_carries_the_whole_film_look(self):
        project = {'style': preset_prompt(), 'mode': 'objects', 'characters': [], 'locations': []}
        scene = {'beat': 'A truck drives along a muddy forest road in autumn.', 'visible_people': False}
        prompt = compile_flow_prompt(project, scene)
        self.assertIn(FILM_FLOW_STYLE, prompt)
        self.assertIn(FILM_GROUNDING, prompt)
        self.assertNotIn('clean crisp focus', prompt)

    def test_other_photo_styles_keep_crisp_focus(self):
        project = {'style': 'Cinematic photorealism, natural light', 'mode': 'objects', 'characters': [], 'locations': []}
        prompt = compile_flow_prompt(project, {'beat': 'A truck on a road.', 'visible_people': False})
        self.assertIn('clean crisp focus', prompt)
        self.assertNotIn(FILM_FLOW_STYLE, prompt)


if __name__ == '__main__':
    unittest.main()
