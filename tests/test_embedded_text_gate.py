from pathlib import Path
import unittest
from PIL import Image, ImageDraw, ImageFont
from imagegen.worker import Worker


class EmbeddedTextGateTests(unittest.TestCase):
    def canvas(self):
        return Image.new('RGB', (1024, 576), (45, 60, 50))

    def font(self, size=28):
        for name in ('arial.ttf', 'DejaVuSans.ttf'):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                pass
        return ImageFont.load_default(size=size)

    def test_white_subtitles_remain_rejected(self):
        for text in ('Winter is coming. We must leave now.',
                     'Зима близко. Нам нужно уходить.'):
            with self.subTest(text=text):
                image = self.canvas()
                ImageDraw.Draw(image).text((180, 505), text, font=self.font(), fill='white')
                self.assertTrue(Worker._has_embedded_text(image))

    def test_coloured_subtitle_remains_rejected(self):
        image = self.canvas()
        ImageDraw.Draw(image).text((145, 500), 'IF YOU SEE YOURSELF - DO NOT LET HIM ENTER',
                                  fill=(165, 225, 245), font=self.font(30))
        self.assertTrue(Worker._has_embedded_text(image))

    def test_speech_bubble_remains_rejected(self):
        image = Image.new('RGB', (1024, 576), (150, 170, 160))
        draw = ImageDraw.Draw(image)
        draw.ellipse((200, 90, 650, 330), fill='white', outline='black', width=3)
        draw.polygon(((300, 305), (280, 355), (360, 305)), fill='white')
        draw.text((265, 175), 'We must leave now!', fill='black', font=self.font())
        self.assertTrue(Worker._has_embedded_text(image))

    def thought(self, paint):
        image = Image.new('RGB', (1024, 576), (221, 221, 221))
        draw = ImageDraw.Draw(image)
        draw.ellipse((380, 60, 660, 290), fill=(250, 243, 228), outline=(70, 45, 35), width=3)
        paint(draw)
        return image

    def test_thought_bubble_with_a_drawing_is_allowed(self):
        def sofa(draw):
            draw.rectangle((450, 130, 600, 200), fill=(90, 95, 70), outline=(50, 30, 20), width=3)
            for x in (455, 590):
                draw.rectangle((x, 200, x + 6, 222), fill=(60, 35, 25))

        def coat(draw):
            draw.polygon(((470, 120), (570, 120), (600, 230), (440, 230)), outline=(60, 35, 25), width=3)
            for y in (150, 175, 200):
                for x in (505, 530):
                    draw.ellipse((x, y, x + 7, y + 7), fill=(60, 35, 25))

        for paint in (sofa, coat):
            with self.subTest(paint=paint.__name__):
                self.assertFalse(Worker._has_embedded_text(self.thought(paint)))

    def test_words_in_any_bubble_remain_rejected(self):
        for text, size in (('NO!', 60), ('Пора идти!', 34), ('Мы купим\nхолодильник', 30)):
            with self.subTest(text=text):
                image = self.thought(lambda draw: draw.multiline_text(
                    (520, 175), text, fill='black', font=self.font(size), anchor='mm'))
                self.assertTrue(Worker._has_embedded_text(image))

    def test_bright_snow_with_ink_strokes_is_allowed(self):
        image = Image.new('RGB', (1024, 576), (221, 232, 235))
        crop = Image.open(Path(__file__).parent / 'fixtures/caption_snow_strokes.png')
        image.paste(crop, (0, 430))
        self.assertFalse(Worker._has_embedded_text(image))

    def test_small_physical_sign_is_allowed(self):
        image = self.canvas()
        draw = ImageDraw.Draw(image)
        draw.rectangle((700, 90, 920, 155), fill=(125, 84, 42))
        draw.text((715, 105), 'NORTHWOOD', fill=(245, 235, 205), font=self.font(20))
        self.assertFalse(Worker._has_embedded_text(image))

    def test_plain_pale_surfaces_are_allowed(self):
        image = self.canvas()
        draw = ImageDraw.Draw(image)
        draw.rectangle((130, 460, 550, 510), fill=(240, 243, 245))
        self.assertFalse(Worker._has_embedded_text(image))


if __name__ == '__main__':
    unittest.main()
