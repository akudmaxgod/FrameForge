"""Frames YouTube keeps for scrubbing: no video is downloaded."""
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from urllib.request import urlopen

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from ..niche_finder.youtube import YDL_OPTS

MAX_FRAMES = 108       # evenly spread over the video
SIZE = (320, 180)
SAME_PICTURE = 9       # mean difference of small copies: below it is the same picture
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}')


class NoFrames(Exception):
    """YouTube has not given the frames of this video."""


def describe_video(video):
    import yt_dlp
    options = {key: value for key, value in YDL_OPTS.items() if key != 'extract_flat'}
    with yt_dlp.YoutubeDL({**options, 'skip_download': True, 'ignore_no_formats_error': True}) as reader:
        info = reader.extract_info('https://www.youtube.com/watch?v=' + video, download=False)
    boards = [f for f in (info or {}).get('formats') or [] if f.get('format_note') == 'storyboard' and f.get('fps')]
    if not boards or not info.get('duration'):
        raise NoFrames(video)
    return info, max(boards, key=lambda f: f.get('width') or 0)


def _sheet(url):
    parts = urlsplit(url)
    if parts.scheme != 'https' or not (parts.hostname or '').endswith('.ytimg.com'):
        raise NoFrames(url[:40])
    with urlopen(url, timeout=20) as reply:
        return Image.open(io.BytesIO(reply.read(5_000_000))).convert('RGB')


def _speech(info):
    from .story import speech
    try:
        return speech(info)
    except Exception:       # captions are optional and YouTube often refuses them
        return []


def load(video, folder, check=lambda: None):
    """{title, duration, chapters, times}; frame number n is kept in folder/n.jpg. Loaded once."""
    folder = folder / video
    ready = folder / 'video.json'
    if ready.is_file():
        return json.loads(ready.read_text(encoding='utf-8'))
    info, board = describe_video(video)
    rows, columns, step = board['rows'], board['columns'], 1 / board['fps']
    total = max(1, min(int(info['duration'] / step), len(board['fragments']) * rows * columns))
    count = min(total, MAX_FRAMES)
    wanted = [round((n + .5) * total / count - .5) for n in range(count)]
    needed = sorted({n // (rows * columns) for n in wanted})
    check()
    with ThreadPoolExecutor(max_workers=4) as executor:
        sheets = dict(zip(needed, executor.map(lambda n: _sheet(board['fragments'][n]['url']), needed)))
    folder.mkdir(parents=True, exist_ok=True)
    width, height = board['width'], board['height']
    for n, frame in enumerate(wanted):
        sheet, place = divmod(frame, rows * columns)
        left, top = place % columns * width, place // columns * height
        sheets[sheet].crop((left, top, left + width, top + height)).resize(SIZE).save(folder / f'{n}.jpg', quality=88)
    result = {'id': video, 'title': info.get('title') or '', 'duration': info['duration'],
              'chapters': len(info.get('chapters') or []), 'speech': _speech(info),
              'parts': [[round(c.get('start_time') or 0), (c.get('title') or '')[:120]] for c in info.get('chapters') or ()], 'times': [round(frame * step, 1) for frame in wanted]}
    ready.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    return result


def pictures(folder, video, count):
    result = []
    for n in range(count):
        with Image.open(folder / video / f'{n}.jpg') as image:
            result.append(image.convert('RGB'))
    return result


def scenes(images):
    """Neighbouring frames of one picture together: [[numbers]]. AI looks at one frame of each."""
    small = [image.resize((32, 18)) for image in images]
    result = []
    for n, image in enumerate(small):
        if result and sum(ImageStat.Stat(ImageChops.difference(image, small[n - 1])).mean) / 3 < SAME_PICTURE:
            result[-1].append(n)
        else:
            result.append([n])
    return result


def sheet(images):
    """Nine numbered frames on one JPEG."""
    canvas, draw_font = Image.new('RGB', (3 * SIZE[0], -(-len(images) // 3) * SIZE[1])), ImageFont.load_default(26)
    draw = ImageDraw.Draw(canvas)
    for n, image in enumerate(images):
        left, top = n % 3 * SIZE[0], n // 3 * SIZE[1]
        canvas.paste(image, (left, top))
        draw.rectangle((left, top, left + 32, top + 32), fill='#000000')
        draw.text((left + 16, top + 16), str(n + 1), fill='#ffffff', font=draw_font, anchor='mm')
    with io.BytesIO() as stream:
        canvas.save(stream, format='JPEG', quality=85)
        return stream.getvalue()


def palette(images, count=5):
    """Main colours of the frames as #rrggbb, the most common first; counted, not guessed."""
    if not images:
        return []
    strip = Image.new('RGB', (32 * len(images), 18))
    for n, image in enumerate(images):
        strip.paste(image.resize((32, 18)), (32 * n, 0))
    small = strip.quantize(colors=count, method=Image.Quantize.MEDIANCUT)
    colours, table = sorted(small.getcolors(), reverse=True), small.getpalette()
    return ['#%02x%02x%02x' % tuple(table[3 * index:3 * index + 3]) for _, index in colours[:count]]
