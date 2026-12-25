"""Collage, speed curve and marks of time as the export counts them, for the comparison with the browser."""
import base64
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from imagegen import montage_collage as collage, montage_motion as motion

SIZE = 1280, 720
folder = Path(sys.argv[1])
for n, colour in enumerate(((200, 60, 50), (50, 160, 90), (60, 90, 200), (220, 190, 70))):
    image = Image.new('RGB', (900, 700), colour)
    image.paste((255, 255, 255), (300, 200, 600, 500))
    image.save(folder / f'p{n}.png')
import wave
from tests.test_montage_extras import rhythm
sound, beats = rhythm(100, 26)
with wave.open(str(folder / 'music.wav'), 'wb') as out:
    out.setparams((1, 2, 11025, 0, 'NONE', ''))
    out.writeframes((sound.clip(-1, 1) * 32000).astype('<i2').tobytes())
row = {'kind': 'collage', 'look': 'light', 'start_ms': 0, 'end_ms': 4000,
       'images': [{'asset_id': 'p0', 'label': 'Башня'}, {'asset_id': 'p1'}, {'asset_id': 'p2', 'label': 'Пристань у старого города'}]}
painter = collage.CollagePainter(SIZE, lambda asset: folder / f'{asset}.png')
black = Image.new('RGB', SIZE)
moments = [120, 700, 2500, 3900]
clip = {'trim_in_ms': 500, 'trim_out_ms': 6500, 'playback_rate': 1.5}
print(json.dumps({
    'beats': list(beats),
    'row': row, 'moments': moments, 'pixels': [base64.b64encode(painter.paint(black, row, t).tobytes()).decode() for t in moments],
    'cells': [[n, *size, collage.cells(n, *size)] for n in (2, 3, 4) for size in (SIZE, (1080, 1920))],
    'clip': clip, 'ramps': {kind: [motion.ramped({**clip, 'speed_ramp': kind}, t) for t in range(0, 4400, 100)] for kind in motion.RAMPS}}))
