"""The room of a building the story is in now.

One place of the story is often a whole building. "In the cellar a red light was on" names the room
once; the next sentences only say who does what, and their frames moved to another room.
"""
import re

from .scene_continuity import previous_shot

ROOMS = {
    'подвал': r'подвале?', 'погреб': r'погребе?', 'коридор': r'коридоре?', 'холл': r'холле?', 'вестибюль': r'вестибюл[ьею]',
    'чердак': r'чердаке?', 'кухня': r'кухн[еюи]', 'спальня': r'спальн[еюи]', 'кабинет': r'кабинете?', 'палата': r'палат[еу]',
    'гостиная': r'гостин(?:ой|ую)', 'столовая': r'столов(?:ой|ую)', 'ванная': r'ванн(?:ой|ую)', 'прихожая': r'прихож(?:ей|ую)',
    'библиотека': r'библиотек[еу]', 'склад': r'складе?', 'гараж': r'гараже?', 'сарай': r'сара(?:й|е)', 'подъезд': r'подъезде?',
    'лаборатория': r'лаборатори[июя]', 'тоннель': r'т[оу]ннел[ьею]', 'пещера': r'пещер[еу]', 'лифт': r'лифте?',
    'basement': r'basement', 'cellar': r'cellar', 'corridor': r'corridor', 'hallway': r'hallway', 'attic': r'attic',
    'kitchen': r'kitchen', 'bedroom': r'bedroom', 'tunnel': r'tunnel', 'cave': r'cave',
}
_IN = re.compile(r'(?<!\w)(?:в|во|на|in|into)\s+(?:конце\s+)?(?:(?:the|a)\s+)?(?:[\w-]+\s+)?(?:'
                 + '|'.join(f'(?P<r{i}>{form}{"а?" if name == "коридор" else ""})' for i, (name, form) in enumerate(ROOMS.items())) + r')(?!\w)', re.I)
_NAMES = list(ROOMS)
# "The door to the cellar", "he looked into the hall": nobody is there yet.
_FROM_AFAR = re.compile(r'(?:двер\w*|вход(?:а|у|ом|ы)?|окн\w*|ключ\w*|посмотр\w*|взгля\w*|загля\w*|показ\w*|звон\w*|позвон\w*|door|entrance|window|key|looked|pointed|called)(?:\s+[\w-]+)?\s*$', re.I)
_LEFT = re.compile(r'(?<!\w)(?:выш(?:ел|ла|ли)|выбежал\w*|выбрал\w*|покинул\w*|вернул\w*|поднял(?:ся|ась|ись)|наружу|на улиц\w*|во двор\w*|left|went out|outside|returned)(?!\w)', re.I)
_NOT_NOW = re.compile(r'(?<!\w)(?:вспомн\w*|вспомина\w*|помни\w*|мечта\w*|предста\w*|когда-то|раньше|если бы|remember\w*|imagin\w*|once)(?!\w)', re.I)
_LIGHT = re.compile(r'(?<!\w)(?:\w*свет\w*|ламп\w*|свеч\w*|фонар\w*|темно|темнот\w*|мрак\w*|полумрак\w*|туман\w*|дым\w*|light\w*|lamp\w*|candle\w*|dark\w*|fog\w*|smoke\w*)(?!\w)', re.I)
_PERSON = re.compile(r'(?<!\w)(?:он|она|они|его|её|ее|их|ему|ей|им|he|she|they|him|her|them)(?!\w)', re.I)
_WENT_OUT = re.compile(r'(?<!\w)(?:погас\w*|потух\w*|выключ\w*|went out|switched off)(?!\w)', re.I)


def _room(text):
    """Last room of the text somebody is in, and the end of its mention."""
    found = None
    for match in _IN.finditer(text):
        if not _FROM_AFAR.search(text[:match.start()]):
            index = next(i for i in range(len(_NAMES)) if match.group(f'r{i}'))
            found = _NAMES[index], match
    return found


def _light(text, names):
    """The sentence that describes the room itself: "In the cellar a red emergency light was on"."""
    for sentence in re.split(r'(?<=[.!?…])\s+', text):
        match = _IN.match(sentence.strip())
        if (match and _LIGHT.search(sentence) and len(sentence) <= 120 and not _PERSON.search(sentence)
                and not any(name.split()[0].casefold()[:4] in sentence.casefold() for name in names)):
            return sentence.strip()
    return ''


def rooms(project):
    """{scene id: what to add to its place} for the frames whose own description forgets the room."""
    names = [c['name'] for c in project.get('characters') or [] if c.get('name')]
    result, previous, room, light = {}, None, '', ''
    for scene in sorted(project.get('scenes') or [], key=lambda item: item['position']):
        data = scene.get('data') or {}
        text, show = str(data.get('source_quote') or ''), str((data.get('frame_cast') or {}).get('show') or '')
        if not previous or data.get('location_ref') != previous['data'].get('location_ref') or not previous_shot(project.get('story') or '', previous, scene):
            room = light = ''
        previous = scene
        found = None if _NOT_NOW.search(text) else _room(text)
        left = _LEFT.search(text)
        if left and (not found or left.start() > found[1].start()):
            room = light = ''
        elif found:
            if found[0] != room:
                light = ''
            room, light = found[0], _light(text, names) or light
        if _WENT_OUT.search(text):
            light = ''
        if room and not data.get('manual_prompt'):
            told = _room(show)
            if told and told[0] != room:
                continue
            own = light if light and light not in text else ''
            if not told or own:
                result[scene['id']] = room + (f'; the room itself: «{own}»' if own else '')
    return result
