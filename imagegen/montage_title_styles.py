"""Caption artwork shared by the browser and montage export."""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).with_name('static') / 'fonts'
STYLES = ('classic', 'motion', 'ribbon', 'minimal', 'gold', 'glass')
FONT_FACES = {'classic': ('literata', 'Regular'), 'motion': ('golos-text', 'Black'),
              'ribbon': ('oswald', 'Bold'), 'minimal': ('manrope', 'Light'),
              'gold': ('spectral', None), 'glass': ('comfortaa', 'Bold')}
ACCENT = {'place': ('#74e0e5', 'МЕСТО'), 'person': ('#c1aaff', 'ПЕРСОНАЖ'),
          'measurement': ('#ffc47d', 'ЦИФРА'), 'date': ('#dfd196', 'ДАТА')}
SS = 2

# Track values are (clock, easing, start, end, delay). Both renderers only
# interpolate these tracks, so changing an entrance updates preview and export together.
_FADE = ('phase', 'linear', 0, 1, 0)
ANIMATIONS = {
    'classic': (440, 270, {'opacity': ('phase', 'smooth', 0, 1, 0)}),
    'motion': (490, 220, {'opacity': _FADE, 'x': ('enter', 'out', -135, 0, 0),
                          'ink_width': ('enter', 'out', 0, 1, .24)}),
    'ribbon': (430, 210, {'opacity': _FADE, 'frame_x': ('enter', 'out', -1, 0, 0)}),
    'minimal': (530, 245, {'opacity': ('leave', 'linear', 0, 1, 0),
                           'height': ('enter', 'out', 0, 1, 0),
                           'ink_opacity': ('enter', 'in', 0, 1, .22)}),
    'gold': (550, 350, {'opacity': _FADE, 'y': ('phase', 'out', 16, 0, 0),
                        'width': ('enter', 'out', 0, 1, 0)}),
    'glass': (475, 280, {'opacity': _FADE, 'y': ('enter', 'out', 52, 0, 0)}),
    'documentary': (540, 390, {'opacity': _FADE, 'y': ('enter', 'out', 8, 0, 0)}),
}

def unit(size):
    return min(size[0] / 1280, size[1] / 720)


@lru_cache(maxsize=128)
def font(style, size, face=None):
    family, default = FONT_FACES[style]
    result = ImageFont.truetype(str(FONTS / (family + '.ttf')), size)
    if face or default:
        result.set_variation_by_name(face or default)
    return result


def _spaced(draw, x, y, text, font, fill, gap):
    for char in text:
        draw.text((x, y), char, font=font, fill=fill, anchor='lt')
        x += font.getlength(char) + gap


def _spaced_width(text, font, gap):
    return sum(font.getlength(char) for char in text) + gap * max(0, len(text) - 1)


def _blocks(text, subtitle, title_font, detail_font, limit):
    from .montage_titles import _wrap
    return _wrap(text, title_font, limit), _wrap(subtitle, detail_font, limit)


def _measure(lines, font):
    return max((font.getlength(line) for line in lines), default=0)


def _shadow(image, radius):
    shadow = Image.new('RGBA', image.size, (4, 9, 17))
    shadow.putalpha(image.getchannel('A').filter(ImageFilter.GaussianBlur(radius)).point(
        lambda opacity: min(255, opacity * 3)))
    return Image.alpha_composite(shadow, image)


def _classic(kind, text, subtitle, s, available):
    _, label = ACCENT[kind]
    headline, detail, tag = font('classic', s(47)), font('classic', s(22)), font('classic', s(14), 'Medium')
    lines, sub = _blocks(text, subtitle, headline, detail, min(available - s(42), s(920)))
    width = max(s(280), round(max(_measure(lines, headline), _measure(sub, detail))) + s(42))
    height = s(61) + len(lines) * s(60) + len(sub) * s(33)
    image = Image.new('RGBA', (width, height))
    draw = ImageDraw.Draw(image)
    center = width // 2
    y = s(12)
    for line in lines:
        draw.text((center, y), line, font=headline, fill='#fffdf7', anchor='mt', stroke_width=s(.6), stroke_fill='#25211c')
        y += s(60)
    for line in sub:
        draw.text((center, y + s(1)), line, font=detail, fill='#f5f0e6', anchor='mt')
        y += s(33)
    y += s(13)
    gap = s(3)
    tag_width = _spaced_width(label, tag, gap)
    _spaced(draw, center - tag_width / 2, y, label, tag, '#fffdf7', gap)
    for sign in (-1, 1):
        start = center + sign * (tag_width / 2 + s(11))
        draw.line((start, y + s(6), start + sign * s(26), y + s(6)), fill='#fffdf7', width=s(1))
    return _shadow(image, s(3)), None


def _motion(kind, text, subtitle, s, available):
    accent, label = ACCENT[kind]
    headline, detail, tag = font('motion', s(47)), font('motion', s(22), 'Medium'), font('motion', s(13), 'Bold')
    lines, sub = _blocks(text, subtitle, headline, detail, min(available - s(84), s(660)))
    width = max(s(240), round(max(_measure(lines, headline), _measure(sub, detail))) + s(84))
    band = len(lines) * s(62) + s(8)
    height = s(39) + band + len(sub) * s(31) + s(16)
    base = Image.new('RGBA', (width, height))
    ink = Image.new('RGBA', base.size)
    panel, draw = ImageDraw.Draw(base), ImageDraw.Draw(ink)
    label_width = round(tag.getlength(label)) + s(31)
    panel.polygon([(0, s(5)), (label_width, s(5)), (label_width - s(8), s(32)), (0, s(32))], fill='#142033')
    draw.text((s(9), s(11)), label, font=tag, fill=accent, anchor='lt')
    panel.polygon([(0, s(33)), (width - 1, s(33)), (width - s(22), s(33) + band), (0, s(33) + band)],
                  fill=accent)
    panel.rectangle((0, s(34), s(5), s(31) + band), fill='#fff8ea')
    y = s(45)
    for line in lines:
        draw.text((s(24), y), line, font=headline, fill='#101a29', anchor='lt')
        y += s(62)
    y = s(44) + band
    for line in sub:
        draw.text((s(23), y), line, font=detail, fill='#ffffff', anchor='lt',
                  stroke_width=s(1), stroke_fill='#141e2c')
        y += s(31)
    return base, ink


def _ribbon(kind, text, subtitle, s, available):
    accent, label = ACCENT[kind]
    headline, detail, tag = font('ribbon', s(44)), font('ribbon', s(21), 'Medium'), font('ribbon', s(16))
    left, label_width = s(58), max(s(140), round(tag.getlength(label)) + s(40))
    x = left + label_width + s(28)
    lines, sub = _blocks(text.upper(), subtitle, headline, detail, available - x - left)
    height = s(27) + len(lines) * s(56) + len(sub) * s(30)
    image = Image.new('RGBA', (available, height), '#183651')
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, available - 1, s(4)), fill=accent)
    draw.rectangle((0, s(5), left + label_width, height), fill='#0d2337')
    draw.rectangle((left + label_width, s(5), left + label_width + s(4), height), fill=accent)
    draw.text((left, height // 2), label, font=tag, fill=accent, anchor='lm')
    y = s(15)
    for line in lines:
        draw.text((x, y), line, font=headline, fill='#ffffff', anchor='lt')
        y += s(56)
    for line in sub:
        draw.text((x, y), line, font=detail, fill='#d1e2f0', anchor='lt')
        y += s(30)
    return image, None


def _minimal(kind, text, subtitle, s, available):
    _, label = ACCENT[kind]
    headline, detail, tag = font('minimal', s(40)), font('minimal', s(20)), font('minimal', s(13), 'Bold')
    lines, sub = _blocks(text, subtitle, headline, detail, min(available - s(55), s(580)))
    width = max(s(125), round(max(_measure(lines, headline), _measure(sub, detail))) + s(55))
    height = s(51) + len(lines) * s(52) + len(sub) * s(30)
    base, ink = Image.new('RGBA', (width, height)), Image.new('RGBA', (width, height))
    ImageDraw.Draw(base).rectangle((s(4), s(5), s(6), height - s(7)), fill='#f1f1f1')
    draw = ImageDraw.Draw(ink)
    y = s(9)
    for line in lines:
        draw.text((s(23), y), line, font=headline, fill='#f8f9fb', anchor='lt')
        y += s(52)
    for line in sub:
        draw.text((s(23), y), line, font=detail, fill='#d4d9e0', anchor='lt')
        y += s(30)
    _spaced(draw, s(23), y + s(9), label, tag, '#c8d1dc', s(3))
    return _shadow(base, s(2)), _shadow(ink, s(4))


def _gold(kind, text, subtitle, s, available):
    from .montage_titles import _font
    gold, soft = (200, 169, 94), '#F4E8C6'
    label = ACCENT[kind][1]
    title_font, detail_font, tag_font = font('gold', s(34)), font('gold', s(17)), _font(s(12))
    lines, detail = _blocks(text, subtitle, title_font, detail_font, min(s(620), available - s(100)))
    gap = s(3)
    body = max(_measure(lines, title_font), _measure(detail, detail_font),
               _spaced_width(label, tag_font, gap) + s(40))
    pad = s(46)
    width = max(s(260), round(body) + pad * 2)
    height = s(22) + s(26) + len(lines) * s(42) + len(detail) * s(25) + s(26)
    image = Image.new('RGBA', (width, height))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=s(4), fill=(9, 12, 17, 226))
    draw.rounded_rectangle((s(2), s(2), width - s(3), height - s(3)), radius=s(3), outline=gold, width=s(2))
    draw.rounded_rectangle((s(9), s(9), width - s(10), height - s(10)), radius=s(2),
                           outline=gold + (120,), width=s(1))
    middle = width // 2
    tag_width = _spaced_width(label, tag_font, gap)
    _spaced(draw, middle - tag_width / 2, s(19), label, tag_font, gold, gap)
    for side in (-1, 1):
        edge = middle + side * (tag_width / 2 + s(14))
        draw.polygon([(edge, s(25)), (edge + s(4), s(29)), (edge, s(33)), (edge - s(4), s(29))], fill=gold)
        draw.line((edge + side * s(10), s(29), edge + side * s(46), s(29)), fill=gold + (150,), width=s(1))
    y = s(48)
    for line in lines:
        draw.text((middle, y), line, font=title_font, fill=soft, anchor='mt')
        y += s(42)
    for line in detail:
        draw.text((middle, y + s(2)), line, font=detail_font, fill=(214, 200, 160), anchor='mt')
        y += s(25)
    draw.polygon([(middle, -s(1)), (middle + s(7), s(6)), (middle, s(13)), (middle - s(7), s(6))],
                 fill=(9, 12, 17, 255), outline=gold)
    return image, None


def _glass(kind, text, subtitle, s, available):
    accent, label = ACCENT[kind]
    headline, detail, tag = font('glass', s(36)), font('glass', s(20), 'Regular'), font('glass', s(13))
    pad = s(26)
    lines, sub = _blocks(text, subtitle, headline, detail, min(available - 2 * pad - s(8), s(530)))
    width = max(s(230), round(max(_measure(lines, headline), _measure(sub, detail))) + 2 * pad + s(4))
    height = s(71) + len(lines) * s(48) + len(sub) * s(29)
    panel = Image.new('RGBA', (width, height))
    draw = ImageDraw.Draw(panel)
    for row in range(height):
        phase = row / height
        draw.line((0, row, width, row), fill=(21, 36, 55, round(125 + 53 * phase)))
    mask = Image.new('L', panel.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=s(23), fill=255)
    image = Image.new('RGBA', panel.size)
    image.paste(panel, mask=mask)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=s(23),
                           outline=(234, 249, 255, 145), width=s(1))
    draw.line((s(29), s(2), width - s(29), s(2)), fill=(255, 255, 255, 123), width=s(1))
    y = s(23)
    for line in lines:
        draw.text((pad, y), line, font=headline, fill='#ffffff', anchor='lt')
        y += s(48)
    for line in sub:
        draw.text((pad, y), line, font=detail, fill='#e3f0f8', anchor='lt')
        y += s(29)
    y += s(11)
    draw.ellipse((pad, y, pad + s(9), y + s(9)), fill=accent)
    _spaced(draw, pad + s(17), y, label, tag, '#d8f1ff', s(2))
    return image, None


_PAINTERS = dict(zip(STYLES, (_classic, _motion, _ribbon, _minimal, _gold, _glass)))


def layers(style, kind, text, subtitle, size):
    width, height = size
    scale = unit(size)
    margin = round(64 * scale)
    # Portrait designs can use the frame width, with the same safe area on both sides.
    available = width if style == 'ribbon' else width - 2 * margin
    base, ink = _PAINTERS[style](kind, text, subtitle, lambda n: max(1, round(n * SS * scale)), available * SS)
    fitted = (max(1, min(width, base.width // SS)), max(1, min(height, base.height // SS)))
    base = base.resize(fitted, Image.Resampling.LANCZOS)
    if ink is not None:
        ink = ink.resize(fitted, Image.Resampling.LANCZOS)
    w, h = fitted
    positions = {
        'classic': ((width - w) // 2, height - round(24 * scale) - h),
        'motion': (margin, round(height * .76) - h),
        'ribbon': (0, height - h),
        'minimal': (margin, round(height * .14)),
        'gold': ((width - w) // 2, height - round(59 * scale) - h),
        'glass': (width - margin - w, height - round(82 * scale) - h),
    }
    x, y = positions[style]
    return base, ink, x, max(0, min(height - h, y))


def plate(style, kind, text, subtitle, size):
    """Return the static RGBA plate and its top-left position in the video frame."""
    base, ink, x, y = layers(style, kind, text, subtitle, size)
    return (base if ink is None else Image.alpha_composite(base, ink)), x, y
