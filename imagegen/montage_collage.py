"""Several pictures of the project on the screen at once. The browser draws the same with static/montage-collage.mjs."""
from functools import lru_cache
import re

from PIL import Image, ImageDraw, ImageOps

from .domain import DomainError

LOOKS = {'dark': '#0E1118', 'light': '#F2EDE2'}
DELAY, ENTER, LEAVE, GROW = 160, 380, 280, .06
_ID = re.compile(r'[A-Za-z0-9_-]{1,100}')


def content(data):
    from .montage_titles import clean_text
    images = data.get('images')
    if data.get('look', 'dark') not in LOOKS:
        raise DomainError('Выберите фон коллажа.')
    if not isinstance(images, list) or not 2 <= len(images) <= 4 or not all(isinstance(image, dict) for image in images):
        raise DomainError('Для коллажа нужно от 2 до 4 картинок.')
    result = []
    for image in images:
        asset = image.get('asset_id')
        if not isinstance(asset, str) or not _ID.fullmatch(asset):
            raise DomainError('Недопустимая картинка коллажа.')
        row = {'asset_id': asset}
        if label := clean_text(image.get('label', ''), 40):
            row['label'] = label
        result.append(row)
    return {'kind': 'collage', 'look': data.get('look', 'dark'), 'title': '', 'unit': '', 'values': [], 'images': result}


def cells(count, width, height):
    """[(left, top, width, height)]: columns on a wide frame, rows on a tall one, a square for four."""
    gap = max(4, round(min(width, height) * .02))
    columns = 2 if count == 4 else 1 if height > width else count
    rows = -(-count // columns)
    w, h = (width - gap * (columns + 1)) / columns, (height - gap * (rows + 1)) / rows
    return [(gap + n % columns * (w + gap), gap + n // columns * (h + gap), w, h) for n in range(count)]


def pose(row, n, time_ms):
    """(shown 0..1, zoom) of one picture."""
    t = time_ms - row['start_ms']
    enter = max(0., min(1., (t - DELAY * n) / ENTER))
    return 1 - (1 - enter) ** 3, 1 + GROW * max(0., min(1., t / (row['end_ms'] - row['start_ms'])))


def fade(row, time_ms):
    return max(0., min(1., (time_ms - row['start_ms']) / 200, (row['end_ms'] - time_ms) / LEAVE))


class CollagePainter:
    def __init__(self, size, path):
        self.size, self.path = size, path
        self.picture = lru_cache(maxsize=8)(self._picture)

    def _picture(self, asset, width, height):
        with Image.open(self.path(asset)) as image:
            return ImageOps.fit(image.convert('RGB'), (round(width * 1.25), round(height * 1.25)), Image.Resampling.LANCZOS)

    def paint(self, frame, row, time_ms):
        """frame and the result are ordinary RGB pictures."""
        from .montage_captions import _font
        from .montage_title_styles import unit
        scale, (width, height) = unit(self.size), self.size
        canvas = Image.new('RGB', self.size, LOOKS[row['look']])
        for n, (image, (left, top, w, h)) in enumerate(zip(row['images'], cells(len(row['images']), width, height))):
            shown, zoom = pose(row, n, time_ms)
            if shown <= 0:
                continue
            source = self.picture(image['asset_id'], w, h)
            box_w, box_h = source.width / zoom, source.height / zoom
            x, y = (source.width - box_w) / 2, (source.height - box_h) / 2
            art = source.resize((round(w), round(h)), Image.Resampling.BILINEAR, box=(x, y, x + box_w, y + box_h))
            if label := image.get('label'):
                font = _font(round(28 * scale), 'Bold')
                while font.getlength(label) > w * .92 and font.size > 8:
                    font = _font(font.size - 1, 'Bold')
                ImageDraw.Draw(art).text((w / 2, h - 22 * scale), label, font=font, fill='#FFFFFF', anchor='ms',
                                         stroke_width=round(font.size * .1), stroke_fill='#0B0F16')
            place = round(left), round(top + (1 - shown) * 60 * scale)
            canvas.paste(art, place, Image.new('L', art.size, round(255 * shown)) if shown < 1 else None)
        opacity = fade(row, time_ms)
        return canvas if opacity >= 1 else Image.blend(frame.convert('RGB'), canvas, opacity)
