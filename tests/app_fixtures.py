import io

from PIL import Image, ImageDraw


def analysis(count=2, characters=True):
    names = ['Ada', 'Ben'] if characters else []
    return {'world': 'Space station', 'characters': [
        {'name': name, 'description': 'Distinct character ' + name, 'wardrobe': {}} for name in names],
        'scenes': [{'beat': f'Event {i}', 'source_quote': f'Event {i}.', 'characters': names,
                    'wardrobe': {}, 'location': 'Station', 'time': 'Day', 'shot': 'Wide',
                    'continuity_before': 'Ada holds compass', 'continuity_after': 'Ben holds compass'}
                   for i in range(count)]}


def png(width=1024, height=576):
    result = io.BytesIO()
    Image.new('RGB', (width, height), '#526880').save(result, format='PNG')
    return result.getvalue()


def panel_png(width=1024, height=576):
    image = Image.new('RGB', (width, height), '#526880')
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width // 2 - 4, height // 2 - 4), fill='#31597a')
    draw.rectangle((width // 2 + 3, 0, width, height // 2 - 4), fill='#806040')
    draw.rectangle((0, height // 2 + 3, width // 2 - 4, height), fill='#35623a')
    draw.rectangle((width // 2 + 3, height // 2 + 3, width, height), fill='#71435a')
    draw.line((width // 2, 0, width // 2, height), fill='white', width=6)
    draw.line((0, height // 2, width, height // 2), fill='white', width=6)
    result = io.BytesIO()
    image.save(result, format='PNG')
    return result.getvalue()


def split_png(width=1024, height=576):
    image = Image.new('RGB', (width, height), '#526880')
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width // 2 - 4, height), fill='#31597a')
    draw.rectangle((width // 2 + 3, 0, width, height), fill='#806040')
    draw.line((width // 2, 0, width // 2, height), fill='white', width=6)
    result = io.BytesIO()
    image.save(result, format='PNG')
    return result.getvalue()
