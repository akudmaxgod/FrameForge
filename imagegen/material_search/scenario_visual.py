"""Visual search requirements for scenes with identifiable subjects."""
import re
from dataclasses import dataclass

from .query_builder import CANONICAL_ENTITIES_MAP

SCENE_PREFIX = 'scene:'
MAX_SCENE_QUERIES = 16


@dataclass(frozen=True)
class Subject:
    query: str
    narration: str
    aliases: tuple[str, ...]


TYPHOON = Subject(
    'Typhoon class submarine',
    r'\b(?:проект\w*\s*(?:№\s*)?941|акул(?:а|ы|е|у|ой|ами|ам)|тайфун\w*|typhoon.class|project\s*941)\b',
    ('Typhoon class', 'Project 941', 'проект 941', 'проекту 941', 'ТК-208', 'TK-208',
     'ТК-202', 'TK-202', 'ТК-12', 'TK-12', 'ТК-13', 'TK-13', 'ТК-17', 'TK-17', 'ТК-20', 'TK-20'),
)
OHIO = Subject(
    'Ohio class submarine',
    r'\b(?:огайо|ohio.class)\b',
    ('Ohio class', 'USS Ohio', 'SSBN-726', 'тип Огайо', 'класс Огайо'),
)
BOREI = Subject(
    'Borei class submarine Project 955',
    r'\b(?:проект\w*\s*(?:№\s*)?955а?|борей|борея|юрий долгорукий|borei.class|project\s*955a?)\b',
    ('Borei', 'Borey', 'Project 955', 'Project 955A', 'проект 955', 'Борей', 'Юрий Долгорукий', 'Yury Dolgorukiy'),
)
BELGOROD = Subject(
    'K-329 Belgorod submarine',
    r'(?:[кk]\s*[-–]?\s*329|подводн\w+\s+лодк\w+[^\n.]{0,55}«белгород»|«белгород»)',
    ('K-329', 'К-329', 'Belgorod submarine', 'submarine Belgorod', 'АПЛ Белгород'),
)
DONSKOY = Subject(
    'TK-208 submarine',
    r'\b(?:дмитри[йя]\s+донско[йг]\w*|[тt][кk]\s*[-–]?\s*208)\b',
    ('TK-208', 'ТК-208', 'Dmitry Donskoy submarine', 'submarine Dmitry Donskoy', 'АПЛ Дмитрий Донской'),
)
SHIPYARD = Subject(
    'Sevmash Severodvinsk',
    r'\b(?:севмаш\w*|sevmash)\b',
    ('Sevmash', 'Севмаш', 'Севмаше', 'Севмашу'),
)

_NAVAL_TEXT = re.compile(r'\b(?:подводн\w*|ракетонос\w*|субмарин\w*|submarines?)\b', re.I)
_VESSEL_VISIBLE = re.compile(r'\b(?:рубк\w*|подводн\w*|лодк\w*|корабл\w*|ракетонос\w*|всплыв\w*|всплыти\w*)\b', re.I)
_VESSEL_CLASSES = (TYPHOON, DONSKOY, OHIO, BOREI, BELGOROD)
_UNSUPPORTED_INTERIOR = re.compile(
    r'\b(?:реактор\w*|кислород\w*|углекисл\w*|парогенератор\w*|ракет\w*\s+шахт\w*|'
    r'прочн\w+\s+корпус\w*|покрыти\w*|бассейн\w*|саун\w*|спортзал\w*|тренаж[её]р\w*|'
    r'внутри|растени\w*|аквариум\w*|клетк\w*|цистерн\w*|отсек\w*|электролиз\w*|турбин\w*)\b', re.I)

# Each action group needs independent evidence in the source metadata.
_VISUALS = {
    'ice': (
        r'\b(?:льд\w*|л[её]д|ледян\w*|подо\s+льдом)\b',
        'ice',
        ('ice', 'iced', 'sea ice', 'pack ice', 'arctic ice', 'лёд', 'льды', 'льду', 'льдом', 'ледяной'),
    ),
    'arctic': (
        r'\bаркти[кч]\w*\b',
        'Arctic',
        ('Arctic', 'Арктика', 'Арктике', 'Арктики'),
    ),
    'surfacing': (
        r'\b(?:всплыв\w*|всплыти\w*|рубк\w*[^.!?]{0,32}\sвыход\w*|из\s+глубины\s+выходит)\b',
        'surfaced',
        ('surfaced', 'surfacing', 'breaks through', 'breaking through', 'на поверхности', 'всплытие', 'всплыла'),
    ),
    'launch': (
        r'\b(?:спустил\w*|спуск\w*)\s+на\s+воду\b',
        'launch ceremony',
        ('launch ceremony', 'ship launch', 'launched', 'спуск на воду', 'спустили на воду'),
    ),
    'parade': (
        r'\b(?:парад\w*|2017\s+года|кронштадт\w*)\b',
        '2017 naval parade',
        ('parade', 'Kronstadt', 'парад', 'Кронштадт', '2017'),
    ),
    'coronation': (
        r'\b(?:коронац\w*|короновал\w*|коронован\w*)\b',
        'coronation',
        ('coronation', 'crowned', 'коронация', 'коронации'),
    ),
    'dragon_flight': (
        r'\b(?:(?:летит|летел\w*|летала|полетел\w*|оседлал\w*)[^.]{0,65}дракон\w*|дракон\w*[^.]{0,65}(?:летит|взлетел\w*))\b',
        'dragon flight',
        ('dragon flight', 'riding dragon', 'dragon rider', 'flying', 'in flight', 'на драконе', 'в полёте'),
    ),
}

_WORLD = re.compile(
    r'\b(?:game of thrones|house of the dragon|игр[аы]\s+престолов|дом[ае]?\s+дракона|'
    r'вестерос\w*|westeros|таргариен\w*|targaryen)\b', re.I)
_LORE_SUBJECTS = (
    Subject('Doom of Valyria illustration', r'\b(?:рок\w*\s+валири\w*|гибел\w*\s+валири\w*|doom of valyria)\b',
            ('Doom of Valyria', 'Рок Валирии', 'гибель Валирии')),
    Subject('Battle of the Gullet House of the Dragon', r'\b(?:битв\w*\s+в\s+глотке|battle of the gullet)\b',
            ('Battle of the Gullet', 'битва в Глотке')),
    Subject('Aegon the Conqueror Westeros', r'\b(?:эйгон\w*\s+завоевател\w*|aegon the conqueror)\b',
            ('Aegon the Conqueror', 'Эйгон Завоеватель', 'Эйгона Завоевателя')),
    Subject('Rhaenyra Targaryen House of the Dragon', r'\b(?:рейнир\w*|rhaenyra)\b',
            ('Rhaenyra', 'Рейнира', 'Рейниры', 'Рейниру')),
    Subject('Balerion the Black Dread Westeros', r'\b(?:балерион\w*|balerion)\b',
            ('Balerion', 'Балерион', 'Балериона')),
)
_JUNK = ('cosplay', 'red carpet', 'premiere interview', 'photoshoot', 'косплей',
         'wallpaper', 'action figure', 'lego', 'scale model', 'plastic model', 'video game',
         'stamp', 'postage', 'medal', 'diagram', 'comparison chart')


def project_profile(project):
    header = ' '.join(str(project.get(key) or '') for key in ('title', 'world'))
    story = str(project.get('story') or '')
    opening = f'{header} {story[:3500]}'
    if _NAVAL_TEXT.search(opening) and re.search(TYPHOON.narration, opening, re.I):
        return 'typhoon_history'
    if _WORLD.search(opening):
        return 'westeros'
    return ''


def _tokens(value):
    return ' '.join(re.findall(r'[^\W_]+', str(value).casefold().replace('ё', 'е')))


def _contains_any(normalized_text, aliases):
    return any(f' {_tokens(alias)} ' in f' {normalized_text} ' for alias in aliases if _tokens(alias))


def _requirement(subject, kind='subject', qualifier=''):
    query = ' '.join(value for value in (subject.query, qualifier) if value)
    return {'action': SCENE_PREFIX + kind, 'subject_entities': list(subject.aliases),
            'generated_queries': [query], 'forbidden_substitutions': list(_JUNK)}


def _vessels(quote):
    subjects = [subject for subject in _VESSEL_CLASSES
                if re.search(subject.narration, quote, re.I)]
    if DONSKOY in subjects and TYPHOON in subjects:
        subjects.remove(TYPHOON)
    return subjects


def _naval_requirement(quote, subjects, nearby):
    if len(subjects) > 1:
        # A single exterior photograph doesn't depict a comparison of two classes.
        return None
    if _UNSUPPORTED_INTERIOR.search(quote):
        return None
    if re.search(SHIPYARD.narration, quote, re.I):
        return _requirement(SHIPYARD, 'shipyard', 'shipyard')
    kinds = [kind for kind in ('parade', 'launch', 'ice', 'surfacing', 'arctic')
             if re.search(_VISUALS[kind][0], quote, re.I)]
    if not subjects and (not kinds or not _VESSEL_VISIBLE.search(quote)):
        return None
    subject = subjects[0] if subjects else nearby
    if not subject:
        return None
    if 'ice' in kinds and 'surfacing' in kinds:
        return _requirement(subject, 'ice_surfacing', 'ice')
    if kinds:
        return _requirement(subject, kinds[0], _VISUALS[kinds[0]][1])
    return _requirement(subject)


def _lore_requirement(quote):
    kind = next((kind for kind in ('coronation', 'dragon_flight')
                 if re.search(_VISUALS[kind][0], quote, re.I)), 'subject')
    qualifier = _VISUALS[kind][1] if kind in _VISUALS else ''
    for subject in _LORE_SUBJECTS:
        if re.search(subject.narration, quote, re.I):
            return _requirement(subject, kind, qualifier)
    normalized_quote = _tokens(quote)
    for name, (english, universe) in sorted(CANONICAL_ENTITIES_MAP.items(), key=lambda entry: -len(entry[0])):
        if universe != 'game_of_thrones' or not _contains_any(normalized_quote, (name, english)):
            continue
        names = (english, *(key for key, value in CANONICAL_ENTITIES_MAP.items() if value == (english, universe)))
        return _requirement(Subject(f'{english} Game of Thrones', '', names), kind, qualifier)
    return None


def visual_intents(segments, profile):
    if profile == 'westeros':
        return {seg['segment_key']: intent for seg in segments
                if (intent := _lore_requirement(seg.get('quote') or ''))}
    if profile == 'typhoon_history':
        names = [_vessels(seg.get('quote') or '') for seg in segments]
        result = {}
        # Before the first named vessel, only a visible naval action can use
        # the documentary's opening subject. Later names reset that context.
        seen_identity = False
        for index, (seg, subjects) in enumerate(zip(segments, names)):
            nearby = _nearby_vessel(segments, names, index)
            if not nearby and not seen_identity and not any(names[max(0, index-2):index+3]):
                nearby = TYPHOON
            intent = _naval_requirement(seg.get('quote') or '', subjects, nearby)
            if intent:
                result[seg['segment_key']] = intent
            seen_identity |= bool(subjects)
        return result
    return {}


def _nearby_vessel(segments, names, index):
    neighbors = set()
    timestamp = segments[index].get('start_ms')
    for step in (-1, 1):
        for gap in (1, 2):
            other = index + step * gap
            if not 0 <= other < len(segments):
                break
            other_time = segments[other].get('start_ms')
            if timestamp is not None and other_time is not None and abs(other_time - timestamp) > 22000:
                break
            if names[other]:
                if len(names[other]) != 1:
                    return None
                neighbors.update(names[other])
                break
    if neighbors == {TYPHOON, DONSKOY}:
        return TYPHOON
    return next(iter(neighbors)) if len(neighbors) == 1 else None


def scene_relevance(item, req):
    if item.get('media_type') not in ('photo','video'):
        return 0.0
    if item.get('media_type') == 'video' and (item.get('duration_ms') or 0) < (req.get('duration_ms') or 0):
        return 0.0
    title = _tokens(item.get('title') or '')
    description = _tokens(item.get('description') or '')
    text = f'{title} {description}'
    if _contains_any(title, _JUNK) or not _contains_any(text, req['subject_entities']):
        return 0.0
    # Metadata for comparison pages often mentions vessels that aren't pictured.
    for subject in _VESSEL_CLASSES:
        expected = tuple(req['subject_entities'])
        if not _contains_any(title, subject.aliases) or set(expected).intersection(subject.aliases):
            continue
        # TK-208 is a member of Project 941.
        if (expected in (TYPHOON.aliases, DONSKOY.aliases)
                and subject in (TYPHOON, DONSKOY)):
            continue
        if expected in (TYPHOON.aliases, DONSKOY.aliases, OHIO.aliases, BOREI.aliases, BELGOROD.aliases):
            return 0.0
    kind = req['action'].removeprefix(SCENE_PREFIX)
    required = ('ice', 'surfacing') if kind == 'ice_surfacing' else (kind,) if kind in _VISUALS else ()
    if any(not _contains_any(text, _VISUALS[detail][2]) for detail in required):
        return 0.0
    if kind in ('ice', 'ice_surfacing', 'arctic', 'surfacing', 'launch', 'parade') and _contains_any(title, ('satellite', 'satelite', 'map')):
        return 0.0
    identity_score = 0.93 if _contains_any(title, req['subject_entities']) else 0.74
    return identity_score + (0.05 if required else 0.0)


def scene_query_groups(rows):
    """One search per distinct subject and view, linked to its eligible scenes."""
    groups = {}
    for row in rows:
        if not (row.get('action') or '').startswith(SCENE_PREFIX):
            continue
        for query in (row.get('user_queries') or row.get('generated_queries') or ())[:1]:
            groups.setdefault(query, set()).add(row['id'])
    keys = list(groups)
    if len(keys) > MAX_SCENE_QUERIES:
        keys = [keys[round(i * (len(keys) - 1) / (MAX_SCENE_QUERIES - 1))]
                for i in range(MAX_SCENE_QUERIES)]
    return {key: groups[key] for key in keys}
