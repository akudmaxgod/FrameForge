import base64
from io import BytesIO
import unittest

from PIL import Image

from imagegen import montage_title_styles as styles
from imagegen.domain import DomainError
from imagegen.montage_titles import motion, preview, resolve, sprite, validate_titles


def card(**updates):
    return {'id': 'a', 'kind': 'place', 'text': 'Великий Зимбабве', 'subtitle': 'Каменный город',
            'clip_id': 'first', 'offset_ms': 100, 'duration_ms': 3000, **updates}


class TitleStyleTests(unittest.TestCase):
    def test_every_style_is_accepted_and_stored_but_classic_stays_implicit(self):
        for style in styles.STYLES:
            stored = validate_titles([card(style=style)])[0]
            self.assertEqual(stored.get('style', 'classic'), style)
        self.assertNotIn('style', validate_titles([card(style='classic')])[0])
        with self.assertRaises(DomainError):
            validate_titles([card(style='comic-sans')])

    def test_each_painted_style_draws_a_distinct_readable_plate_for_every_kind(self):
        seen = set()
        for style in styles.STYLES:
            for kind in ('place', 'person', 'measurement', 'date'):
                image, x, y = sprite(kind, 'Гертруда Катон-Томпсон', 'Британский археолог', (1280, 720), style)
                self.assertGreater(image.width, 100)
                self.assertGreater(image.height, 40)
                self.assertTrue(0 <= x < 1280 and 0 <= y <= 720 - image.height + 1, (style, kind, x, y))
                self.assertGreater(image.getchannel('A').getbbox()[2], 50)
            seen.add(sprite('place', 'Рим', '', (1280, 720), style)[0].tobytes())
        self.assertEqual(len(seen), len(styles.STYLES))

    def test_plates_scale_with_the_video_size_and_wrap_long_text(self):
        small = sprite('place', 'Рим', '', (1280, 720), 'ribbon')[0]
        large = sprite('place', 'Рим', '', (2560, 1440), 'ribbon')[0]
        self.assertAlmostEqual(large.width / small.width, 2, delta=.1)
        long = sprite('person', 'Очень длинное имя ' * 6, 'и длинная должность ' * 4, (1280, 720), 'gold')[0]
        self.assertLessEqual(long.width, 1280)

    def test_styles_have_distinct_bundled_cyrillic_fonts(self):
        families = set()
        for style in styles.STYLES:
            face = styles.font(style, 40)
            families.add(face.getname()[0])
            self.assertNotEqual(bytes(face.getmask('Ж')), bytes(face.getmask('Я')))
            family = styles.FONT_FACES[style][0]
            self.assertTrue((styles.FONTS / f'{family}-OFL.txt').is_file())
        self.assertEqual(len(families), len(styles.STYLES))

    def test_full_text_fits_at_three_supported_frame_sizes(self):
        for size in ((1280, 720), (1920, 1080), (1080, 1920)):
            width, height = size
            positions = set()
            for style in styles.STYLES:
                with self.subTest(style=style, size=size):
                    long_text = 'Сверхпротяжённый' * 5
                    subtitle = 'Группа археологов возвращается с полевых работ на окраине поселения.'
                    image, x, y = sprite('person', long_text, subtitle, size, style)
                    positions.add((x, y))
                    self.assertGreaterEqual(x, 0)
                    self.assertGreaterEqual(y, 0)
                    self.assertLessEqual(x + image.width, width)
                    self.assertLessEqual(y + image.height, height)
            self.assertEqual(len(positions), len(styles.STYLES))
        self.assertEqual(sprite('place', 'Рим', '', (1280, 720), 'ribbon')[0].width, 1280)
        self.assertGreater(sprite('place', 'Рим', '', (1280, 720), 'glass')[1], 640)
        gold, x, _ = sprite('place', 'Рим', '', (1280, 720), 'gold')
        self.assertAlmostEqual(x + gold.width / 2, 640, delta=1)

    def test_every_style_has_a_distinct_entrance(self):
        base = {'kind': 'place', 'start_ms': 0, 'end_ms': 4000}
        entrances = {motion({**base, 'style': style}, 100) for style in styles.STYLES}
        self.assertEqual(len(entrances), len(styles.STYLES))
        for style in styles.STYLES:
            self.assertEqual(motion({**base, 'style': style}, 2000).opacity, 1)

    def test_preview_uses_the_same_artwork_and_geometry_as_export(self):
        for width, height in ((1280, 720), (1920, 1080), (1080, 1920)):
            for style in styles.STYLES:
                data = preview({'kind': 'place', 'text': 'Рим', 'subtitle': 'Лацио', 'style': style,
                                'width': width, 'height': height})
                art = self.decode(data['image'])
                if data.get('ink'):
                    stacked = Image.alpha_composite(self.decode(data['base']), self.decode(data['ink']))
                    self.assertEqual(stacked.tobytes(), art.tobytes())
                expected, x, y = sprite('place', 'Рим', 'Лацио', (width, height), style)
                self.assertEqual((data['x'], data['y']), (x, y))
                self.assertEqual(art.tobytes(), expected.tobytes())

    @staticmethod
    def decode(data):
        with Image.open(BytesIO(base64.b64decode(data.split(',')[1]))) as image:
            return image.copy()

    def test_style_survives_resolution_against_the_timeline(self):
        timeline = {'duration_ms': 8000, 'clips': [{'edit_clip_id': 'first', 'start_ms': 0, 'base_duration_ms': 8000}]}
        resolved = resolve(validate_titles([card(style='minimal')]), timeline)
        self.assertEqual(resolved[0]['style'], 'minimal')


if __name__ == '__main__':
    unittest.main()
