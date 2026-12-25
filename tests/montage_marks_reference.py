"""The marks as the export draws them, for the comparison with the browser."""
import base64
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from imagegen import montage_marks as marks

SIZE = 1280, 720
ROWS = [
    {'kind': 'arrow', 'look': 'gold', 'title': 'Главный вход', 'points': [{'x': .12, 'y': .3}, {'x': .3, 'y': .6}]},
    {'kind': 'outline', 'look': 'red', 'title': 'Башня', 'points': [{'x': .4, 'y': .1}, {'x': .55, 'y': .45}]},
    {'kind': 'route', 'look': 'blue', 'points': [{'x': .45, 'y': .85, 'label': 'Венеция'}, {'x': .6, 'y': .6, 'label': 'Акра'},
                                                 {'x': .8, 'y': .7}, {'x': .93, 'y': .3, 'label': 'Пекин'}]},
]
cases = []
for row in ROWS:
    for share in (.35, 1):
        art, x, y = marks.picture(row, SIZE, share)
        frame = Image.new('RGB', SIZE, '#7a8a70')
        frame.paste(art, (x, y), art)
        cases.append({'art': marks.geometry(row, SIZE), 'share': share, 'box': [x, y, *art.size],
                      'pixels': base64.b64encode(frame.crop((x, y, x + art.width, y + art.height)).tobytes()).decode()})
clock = [{**row, 'start_ms': 1000, 'end_ms': 1000 + length} for row in ROWS for length in (1500, 9000)]
times = [1000 + step * 137 for step in range(70)]
print(json.dumps({'cases': cases, 'clock': clock, 'times': times,
                  'reach': [[marks.reach(row, time) for time in times] for row in clock]}))
