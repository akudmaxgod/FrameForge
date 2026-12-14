"""Source-bound documentary inserts for historical, urban and technical stories."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
import re
from unicodedata import normalize

from .ranking import normalize_requirement

MAX_SLOTS = 14
MIN_GAP_MS = 8_000
AUTO_SEARCH_VERSION = 10

# Established names can differ from mechanical romanization. The full English
# label also disambiguates locations with the same name.
_PLACE_NAMES = {
    'централия': ('Centralia', 'Pennsylvania'),
    'пенсильвания': ('Pennsylvania', ''),
    'бирнсвилл': ('Byrnesville', ''),
    'помпеи': ('Pompeii', ''),
    'геркуланум': ('Herculaneum', ''),
    'везувий': ('Vesuvius', ''),
    'великий зимбабве': ('Great Zimbabwe', ''),
    'хами': ('Khami', ''),
    'петра': ('Petra', ''),
    'троя': ('Troy', ''),
    'карфаген': ('Carthage', ''),
    'ангкор': ('Angkor', ''),
    'припять': ('Pripyat', ''),
    'чернобыль': ('Chernobyl', ''),
    'мачу-пикчу': ('Machu Picchu', ''),
}
_ROMANIZATION = str.maketrans(dict(zip(
    'абвгдеёжзийклмнопрстуфхцчшщъыьэюя',
    ('a','b','v','g','d','e','yo','zh','z','i','y','k','l','m','n','o','p','r','s','t','u',
     'f','kh','ts','ch','sh','shch','','y','','e','yu','ya'),
)))
_URBAN = re.compile(r'\b(?:город\w*|пос[её]л\w*|столиц\w*|улиц\w*|квартал\w*|city|town|borough|village|street)\b', re.I)
_STREET = re.compile(r'\b(?:улиц\w*|дорог(?:а|и|у|е|ам|ами|ах)?|шоссе|трасс\w*|тротуар\w*|перекр[её]ст\w*|street\w*|road\w*|highway)\b', re.I)
_ABANDONED = re.compile(r'\b(?:заброш\w*|опустел\w*|пустыр\w*|снос\w*|снес[лёе]\w*|пуст\w+ (?:участ\w*|улиц\w*)|abandoned|ghost town|demolish\w*)\b', re.I)
_FIRE = re.compile(r'\b(?:пожар\w*|огонь|дым\w*|тле\w*|горен\w*|загор\w*|fire|smoke|burn\w*)\b', re.I)
_UNDERGROUND = re.compile(r'\b(?:подзем\w*|шахт\w*|уголь\w*|выработ\w*|пласт\w*|под (?:улиц\w*|город\w*|земл[её]й)|underground|coal|mine)\b', re.I)
_BUILT = re.compile(r'\b(?:дом(?:а|ов|е|ами)?|здани\w*|строени\w*|жил\w+ квартал\w*|руин\w*|посёл\w*|buildings?|houses?|ruins?|settlements?)\b', re.I)
_PAST_SETTLEMENT = re.compile(
    r'\b(?:строились|возникали|выросл[аои]?|встречались на улиц\w*|(?:открывал|закрывал)\w* магазин\w*)\b', re.I
)
_RESIDENTIAL_REMAINS = re.compile(
    r'\b(?:бывш\w+\s+жил\w+|прежн\w+\s+дом\w*|где\s+раньше\s+стояли\s+дома|'
    r'(?:former|abandoned)\s+residential|where\s+houses\s+once\s+stood)\b', re.I
)
_NEIGHBORHOOD_DETAILS = tuple(re.compile(term, re.I) for term in (
    r'\b(?:магазин\w*|лавк\w*|shops?)\b',
    r'\b(?:церк\w*|храм\w*|church(?:es)?)\b',
    r'\b(?:сосед\w*|жител\w*|дома?|houses?|neighbors?)\b',
))
_PAST_LIFE = re.compile(r'\b(?:был[аио]?|жил[аио]?|стоял[аио]?|служил[аио]?|used to be|were|was)\b', re.I)
_ROAD_ONLY = re.compile(
    r'\b(?:skyline|highway|expressway|interstate|graffiti|gas vent|trench|mineshaft|'
    r'roadcut|road damage|subsidence|motorway|subsurface coal fire|underground coal fire|smoke rising)\b', re.I
)
_ARCHIVE_KINDS = {'archive', 'archive_settlement'}
_MINE_LAYOUT = re.compile(r'\b(?:проход\w*|штрек\w*|выработ\w*|горн\w+ (?:работ|техник)\w*|mine workings|mineshaft)\b', re.I)
_NO_ABANDONED = re.compile(r'\b(?:не\s+(?:в\s+)?|без\s+)(?:заброш\w+|пуст\w+\s+(?:участ\w+|улиц\w+)|abandoned)\b', re.I)
_INDIRECT_LAYOUT = re.compile(r'\b(?:важнее|сложнее|кроме|в отличие от|more important than|unlike)\b', re.I)
_ANTHRACITE = re.compile(r'\b(?:антрацит\w*|anthracite)\b', re.I)
_DIAGRAM_CAPTION = re.compile(
    r'^\s*(?:(?:english|русский):\s*)?(?:(?:this is|a|an|the|technical)\s+)*'
    r'(?:schematic|diagram|cross.section(?:al)? drawing)\b', re.I
)
_COAL = re.compile(r'\b(?:уголь|угл[яюеём]|углём|угли|углей|углями|углях|антрацит\w*|anthracite|coal)\b|\bугольн\w*\s+(?:пласт|шахт|добыч|месторожд)\w*', re.I)
_COAL_MARKERS = re.compile(r'\b(?:coal|anthracite|уголь|антрацит)\b', re.I)
_VISUAL_EXCLUSIONS = re.compile(r'\b(?:wallpaper|page banner|gameplay|screenshot)\b', re.I)
_NON_VIEW = re.compile(r'\b(?:flag of|seal of|coat of arms|locator icon|text document|portrait of|newspaper article|postage stamp|sample label|specimen label|coin)\b', re.I)


_MAP = re.compile(
    r'\b(?:карт[аеуыой]|маршрут\w*|торгов\w+\s+пут\w*|располагал\w*|расположен\w*|'
    r'находил\w*|на берегу|между рек\w*|map|routes?|located|situated|on the banks?)\b', re.I)
_THEN = re.compile(
    r'\b(?:когда-то|прежде|тогда|в прошлом|архив\w*|в те годы|в те времена|'
    r'historic(?:al)?|formerly|in those days|archival|archive)\b', re.I)
_NOW = re.compile(
    r'\b(?:сегодня|сейчас|ныне|теперь|в наши дни|до наших дней|нынешн\w*|'
    r'today|nowadays|present.day|modern day|still stands)\b', re.I)
_LAYOUT = re.compile(
    r'\b(?:планировк\w*|вид сверху|с высоты|городск\w+\s+квартал\w*|'
    r'пригород\w*|площадь\s+города|city layout|street grid|aerial|overhead)\b', re.I)
_DETAIL = re.compile(
    r'\b(?:кладк\w*|резьб\w*|барельеф\w*|фреск\w*|архитектурн\w+\s+детал\w*|'
    r'masonry|carving|fresco|relief|stonework)\b', re.I)
_MECHANISM = re.compile(
    r'\b(?:разрез\w*|пласт\w*|сло[йеиёв]\w*|схем\w*|проходил\w*|тянул\w*|'
    r'на глубине|под земл[её]й|под поверхностью|под городом|под улиц\w*|'
    r'движен\w*|соедин\w*|разветв\w*|поступал\w*|протека\w*|'
    r'cross.section|layers?|beneath|below|underground|underneath|diagram|flowed|connect\w*)\b', re.I)
_YEAR = re.compile(r'\b(?:1[5-9]\d{2}|20[0-2]\d)\b')
_CENTURY = re.compile(r'\b(?:[ivxlc]{2,}\s+век\w*|\d{1,2}(?:st|nd|rd|th)\s+century)\b', re.I)
_DIAGRAMS = (
    ('coal mine', ('шахт', 'уголь', 'выработк', 'coal mine', 'mineshaft', 'mine workings')),
    ('aqueduct', ('акведук', 'водовод', 'водосток', 'канализац', 'aqueduct', 'sewer')),
    ('volcano', ('вулкан', 'магм', 'лавов', 'volcano', 'magma', 'lava')),
    ('geology', ('геолог', 'грунтов', 'разлом', 'geology', 'geological', 'fault line')),
    ('tunnel', ('тоннел', 'туннел', 'подземных ход', 'tunnel')),
    ('archaeological stratigraphy', ('культурный слой', 'культурные слои', 'стратиграф', 'stratigraphy')),
)
_TYPE_MARKERS = {
    'map': r'\b(?:maps?|atlas|cartograph\w*|plan of|street plan|town plan|city plan|'
           r'карт(?:а|ы|е|у|ой)|атлас|план (?:города|местности))\b',
    'mine_map': r'\b(?:mine workings|mine plan|mine layout|mineshafts?|mining map|шахт\w*|выработ\w*)\b',
    'diagram': r'\b(?:cross.section|cut.away|diagrams?|schematic|section view|stratigraph\w*|разрез|схем[ауы])\b',
    'archive': r'\b(?:archive|archival|historic(?:al)? photograph|old photograph|postcards?|'
               r'photographs? from|архив\w*|открытк\w*|историческ\w+ (?:фото|снимок))\b',
    'archive_settlement': r'\b(?:town|village|street|neighborhood|neighbourhood|houses?|stores?|church|borough|'
                          r'город\w*|улиц\w*|дома?)\b',
    'residential_remains': r'\b(?:avenues?|residential streets?|abandoned streets?|alleys?|sidewalks?|'
                           r'empty streets?|overgrown streets?|улиц\w*|тротуар\w*|переул\w*)\b',
    'modern': r'\b(?:photographs?|panorama|street view|современн\w*|фото|панорам\w*)\b',
    'aerial': r'\b(?:aerial|from above|overhead|bird.s.eye|с воздуха|аэрофото\w*|вид сверху)\b',
    'place': r'\b(?:street|view|town|city|borough|village|ruins|monument|centre|center|houses?|landscape|photograph|город\w*|руин\w*|улиц\w*|вид)\b',
    'street': r'\b(?:streets?|avenues?|roads?|highways?|routes?|intersections?|улиц\w*|дорог(?:а|и|у|е|ам|ами|ах)?|шоссе)\b',
    'abandoned': r'\b(?:abandon\w*|ghost town|vacant|demolish\w*|empty lots?|deserted|заброш\w*|пустыр\w*)\b',
    'incident': r'\b(?:mine fire|coal (?:mine |seam )?fire|underground fire|fire (?:under|beneath)|smoke|subsidence|burned|damaged highway|пожар\w*|дым\w*)\b',
    'coal_detail': r'\b(?:anthracite|bituminous|coal (?:sample|lump|piece|seam|bed|rock)|(?:lump|sample|piece|seam) of coal|кус\w+ угля|пласт\w* угля)\b',
    'detail': r'\b(?:masonry|stonework|carv\w*|fresco|relief|close.up|кладк\w*|резьб\w*|фреск\w*|барельеф\w*)\b',
}
_MARKERS = {kind: re.compile(pattern, re.I) for kind, pattern in _TYPE_MARKERS.items()}
_UNSUITABLE = re.compile(
    r'\b(?:fictional|fan art|fantasy|ai.generated|in the style of|imaginary|'
    r'reconstruction|reconstructed|model of|game map|вымышлен\w*|реконструкци\w*|фэнтези)\b', re.I)
_GENERIC_PLACE = re.compile(
    r'(?i)(?:.*\b(?:обстановк[аи]|фрагмент\w*|неизвестн\w*)\b.*|'
    r'(?:старый |древний |пустой |заброшенный )?(?:город|городская улица|пустая улица|улица|долина|холм|гора|штольня|шахта|'
    r'тоннель|дом|двор|центр|городские улицы|архив|лес|руины|раскопки|музей|city|town|street|mine|valley|hill|ruins))')
_WORD = re.compile(r'[^\W_]+', re.UNICODE)
_NAMED_SETTLEMENT = re.compile(
    r'(?i:\b(?:город|пос[её]лок|деревня|town|village)\s+(?:называл(?:ся|ась)|под названием|called|named))'
    r'\s+[«"“]?([A-ZА-ЯЁ][\w’-]*(?:[ -][A-ZА-ЯЁ][\w’-]*){0,3})'
)


@lru_cache(maxsize=4096)
def _words(value):
    return tuple(_WORD.findall(normalize('NFC', value).casefold().replace('ё', 'е')))


def _contains(label, text):
    wanted = _words(label)
    actual = _words(text)
    return bool(wanted) and any(actual[index:index + len(wanted)] == wanted
                                for index in range(len(actual) - len(wanted) + 1))


def _place_in_story(place, text):
    if _contains(place, text):
        return True
    from ..entity_identity import words
    label = tuple(words(place))
    actual = tuple(words(text))
    return bool(label) and any(actual[index:index + len(label)] == label
                               for index in range(len(actual) - len(label) + 1))


def _specific_place(value):
    return (isinstance(value, str) and 2 <= len(value) <= 100
            and any(word[0].isupper() for word in _WORD.findall(value))
            and not _GENERIC_PLACE.fullmatch(value.strip()))


def _place_labels(name):
    latin, region = _PLACE_NAMES.get(name.casefold(), ('', ''))
    if not latin and re.search(r'[а-яё]', name, re.I):
        latin = name.casefold().translate(_ROMANIZATION)
    return tuple(dict.fromkeys(value for value in (name, latin) if value)), region


def _search_label(subject):
    english = next((name for name in reversed(subject) if re.search(r'[a-zA-Z]', name)), subject[0])
    region = _place_labels(subject[0])[1]
    return f'{english} {region}' if region else english


def _primary_place(places, world, story, title):
    from collections import Counter
    from ..entity_identity import words

    counts = {}
    tokens = words(story)
    for name in places:
        label = words(name)
        if not label:
            continue
        if len(label) not in counts:
            counts[len(label)] = Counter(zip(*(tokens[i:] for i in range(len(label)))))
    def score(name):
        label = words(name)
        mentions = counts.get(len(label), {}).get(label, 0)
        return 10 * _place_in_story(name, title) + 6 * _place_in_story(name, world) + min(12, mentions)
    return max(places, key=score, default='') if any(score(name) for name in places) else ''


def place_context(project, known_places):
    title, world, story = (str(project.get(key) or '') for key in ('title', 'world', 'story'))
    stated = [m.group(1) for m in _NAMED_SETTLEMENT.finditer(story)]
    places = list(dict.fromkeys(name.strip() for name in (*known_places, *stated) if _specific_place(name)))
    primary = _primary_place(places, world, story, title)
    return places, primary, bool(primary and _URBAN.search(' '.join((title, world, story[:3500]))))


def plan_slots(segments, scene_data, known_places, clips, *, place='', project=None,
               include_illustrations=False):
    """Choose spaced slots supported by the story and a usable timeline interval."""
    places, primary, _ = place_context(project or {}, known_places)
    aliases = tuple(dict.fromkeys(alias.strip() for alias in place.split('/') if alias.strip()))
    ranked_places = sorted(places, key=len, reverse=True)
    result = []
    last = float('-inf')
    used_coal_detail = False

    ordered = sorted(segments, key=lambda s: s['start_ms'] if s.get('start_ms') is not None else -1)
    for index, seg in enumerate(ordered):
        quote = (seg.get('quote') or '').strip()
        start, end = seg.get('start_ms'), seg.get('end_ms')
        origin = [clips.get(cid) for cid in seg.get('origin_clip_ids', ())]
        if (not quote or not origin or start is None or end is None or not 1700 <= end - start <= 18000
                or any(not c or c.get('excluded') or c.get('media_replacement_locked')
                       or c.get('footage_overlay') or c.get('source_kind') == 'footage' for c in origin)):
            continue

        scene = scene_data.get(seg.get('scene_id'), {})
        named = [name for name in ranked_places if _place_in_story(name, quote)]
        mentioned = primary if primary in named else next(iter(named), '')
        linked = next((scene[key] for key in ('location_ref', 'location') if scene.get(key) in places), '')
        name = mentioned or linked or primary or (places[0] if len(places) == 1 else '')
        subject = _place_labels(name)[0] if name else ()
        if aliases and (not name or any(_contains(alias, name) or _contains(name, alias) for alias in aliases)):
            subject = aliases

        topic = next(((label, terms) for label, terms in _DIAGRAMS
                      if any(term in quote.casefold() for term in terms)), None)
        year = _YEAR.search(quote)
        date = year.group() if year else ''
        search_name = _search_label(subject) if subject else ''
        built_context = bool(mentioned or linked or _URBAN.search(quote) or _BUILT.search(quote)
                             or _STREET.search(quote))
        if subject and _MAP.search(quote) and _MINE_LAYOUT.search(quote):
            kind = 'mine_map'
            queries = [f'{search_name} mine workings map']
        elif subject and _MAP.search(quote) and (not topic or named or _contains('на карте', quote)):
            kind = 'map'
            queries = [f'{search_name} map']
        elif subject and _FIRE.search(quote) and _UNDERGROUND.search(quote) and (not topic or not _MECHANISM.search(quote)):
            kind, date = 'incident', ''
            queries = [f'{search_name} mine fire', f'{search_name}']
        elif topic and _MECHANISM.search(quote):
            kind, subject, date = 'diagram', (topic[0],), ''
            queries = [f'{topic[0]} cross section diagram']
        elif not subject:
            if not include_illustrations or not _COAL.search(quote):
                continue
            kind, date, subject = 'coal_detail', '', ('coal', 'anthracite')
            queries = ['anthracite coal sample']
        elif _STREET.search(quote) and _RESIDENTIAL_REMAINS.search(quote):
            kind = 'residential_remains'
            queries = [f'{search_name} abandoned avenue', f'{search_name} empty streets']
        elif _PAST_LIFE.search(quote) and sum(bool(detail.search(quote)) for detail in _NEIGHBORHOOD_DETAILS) >= 2:
            kind = 'archive_settlement'
            queries = [f'{search_name} historical street photograph', f'{search_name} historic town photograph']
        elif built_context and (_NOW.search(quote) or (date and int(date) >= 2000)):
            kind = 'modern'
            queries = [f'{search_name} photograph', f'{search_name}']
        elif built_context and (_THEN.search(quote) or _CENTURY.search(quote) or date or _PAST_SETTLEMENT.search(quote)):
            kind = 'archive'
            queries = [f'{search_name} {date or "historical"} photograph', f'{search_name}']
        elif _LAYOUT.search(quote) and not _INDIRECT_LAYOUT.search(quote):
            kind = 'aerial'
            queries = [f'{search_name} aerial view', f'{search_name}']
        elif _DETAIL.search(quote):
            kind = 'detail'
            queries = [f'{search_name} architecture detail', f'{search_name}']
        elif _ABANDONED.search(quote) and not _NO_ABANDONED.search(quote):
            kind = 'abandoned'
            queries = [f'{search_name} abandoned', f'{search_name}']
        elif _STREET.search(quote):
            kind = 'street'
            queries = [f'{search_name} streets', f'{search_name}']
        elif include_illustrations and _COAL.search(quote):
            kind, date, subject = 'coal_detail', '', ('coal', 'anthracite')
            queries = ['anthracite coal sample']
        elif mentioned or (primary and start < 10000 and _URBAN.search(quote)):
            kind = 'place'
            queries = [f'{search_name}']
        else:
            continue
        if kind == 'coal_detail' and used_coal_detail:
            continue
        if start - last < MIN_GAP_MS:
            # Two neighboring views can establish a contrast without waiting a full beat.
            previous = result[-1][1] if result else {}
            contrast = (previous.get('action'), kind) in {
                ('archive', 'modern'), ('incident', 'diagram'), ('map', 'archive'),
                ('archive', 'residential_remains')
            }
            if not (contrast and start >= previous['end_ms'] - 1):
                continue
        result.append((seg, {'action': kind, 'subject_entities': list(subject),
                             'location': subject[0] if kind not in ('diagram', 'coal_detail') else '',
                             'period': date, 'generated_queries': queries, 'end_ms': end}))
        if kind == 'coal_detail':
            used_coal_detail = True
            previous_quote = (ordered[index-1].get('quote') or '') if index else ''
            if _ANTHRACITE.search(f'{previous_quote} {quote}'):
                result[-1][1]['mandatory_details'] = ['anthracite']
        last = start

    if len(result) > MAX_SLOTS:
        # Keep the geographical introduction and a representative slot of
        # each visual format, then distribute the remainder across the story.
        anchors = {}
        for seg, intent in result:
            anchors.setdefault(intent['action'], seg['segment_key'])
        keep = set(list(dict.fromkeys([result[0][0]['segment_key'], *anchors.values()]))[:MAX_SLOTS])
        remainder = [seg for seg, _ in result if seg['segment_key'] not in keep]
        capacity = MAX_SLOTS - len(keep)
        if capacity == 1:
            keep.add(remainder[-1]['segment_key'])
        elif capacity > 1:
            keep.update(remainder[round(i * (len(remainder)-1) / (capacity-1))]['segment_key']
                        for i in range(capacity))
        result = [row for row in result if row[0]['segment_key'] in keep]
    return {seg['segment_key']: {k: v for k, v in intent.items() if k != 'end_ms'}
            for seg, intent in result}


def query_groups(requirements):
    grouped = defaultdict(list)
    for raw in requirements:
        req = normalize_requirement(dict(raw))
        for q in (req.get('user_queries') or req.get('generated_queries') or [])[:2]:
            grouped[q].append(req)
    return grouped


def metadata_relevance(item, req):
    """Require evidence in the source record itself before suggesting a shot."""
    kind = req.get('action')
    media = item.get('media_type')
    if (kind not in _MARKERS or media not in ('photo', 'image', 'video')
            or item.get('rights_status') != 'recorded_license'):
        return 0
    if media == 'video' and ((item.get('duration_ms') or 0) < (req.get('duration_ms') or 0)
                             or kind in ('map', 'mine_map', 'diagram', 'archive', 'archive_settlement')):
        return 0
    category = item.get('provider_metadata') or {}
    title = item.get('title') or ''
    description = item.get('description') or ''
    caption = f'{title} {description}'
    text = ' '.join((caption, str(category.get('categories') or '')))
    if (_UNSUITABLE.search(caption) or _VISUAL_EXCLUSIONS.search(caption)
            or _NON_VIEW.search(title)):
        return 0
    if any(_contains(term, caption) for term in req.get('forbidden_substitutions', ())):
        return 0

    subject = req.get('subject_entities') or ()
    if kind == 'diagram':
        stem = {'coal mine': r'\b(?:coal|anthracite|mine workings|mineshaft|шахт\w*)\b',
                'aqueduct': r'\b(?:aqueduct|sewer|акведук\w*)\b',
                'archaeological stratigraphy': r'\b(?:stratigraph\w*|cultural layers?|стратиграф\w*)\b'}
        if not subject or not (_contains(subject[0], text) or
                (subject[0] in stem and re.search(stem[subject[0]], text, re.I))):
            return 0
    elif not any(_contains(name, text) or _place_in_story(name, text) for name in subject):
        return 0

    if req.get('location'):
        region = _place_labels(req['location'])[1]
        if region and not _contains(region, text):
            # Commons accepts US state abbreviations. A qualified identity
            # such as this mine fire also identifies its location.
            names = _place_labels(req['location'])[0]
            qualified = region == 'Pennsylvania' and any(
                _contains(f'{name} PA', text) or _contains(f'{name} mine fire', text) for name in names)
            if not qualified:
                return 0
        if region == 'Pennsylvania' and re.search(r'\b(?:Centralia[, ]+)(?:Illinois|Missouri|Washington|Kansas|Ohio|Virginia)\b',
                                                 caption, re.I):
            return 0

    photo_years = [int(y) for y in _YEAR.findall(str(category.get('original_date') or ''))]
    title_years = [int(y) for y in _YEAR.findall(title)]
    years = photo_years or title_years
    period = req.get('period')
    if period and years and all(abs(int(period) - year) > 12 for year in years):
        return 0
    if kind not in ('map', 'mine_map', 'diagram') and (_MARKERS['map'].search(title) or _MARKERS['diagram'].search(title)):
        return 0
    if kind == 'diagram' and not (_MARKERS['diagram'].search(title) or _DIAGRAM_CAPTION.search(description)
                                  or (category.get('mime') == 'image/svg+xml' and _MARKERS['diagram'].search(caption))):
        return 0
    if kind == 'mine_map' and not (_MARKERS['map'].search(caption) and _MARKERS[kind].search(caption)):
        return 0
    if kind in _ARCHIVE_KINDS:
        if (_MARKERS['abandoned'].search(title) or 'graffiti highway' in title.casefold()
                or re.search(r'\b(?:clearing that was once|site of the former town|vacant lots)\b', description, re.I)):
            return 0
        if (years and min(years) >= 2000) or (period and not years):
            return 0
        if not years and not _MARKERS['archive'].search(caption):
            return 0
        if kind == 'archive_settlement' and (_ROAD_ONLY.search(title) or not _MARKERS[kind].search(caption)):
            return 0
    elif kind == 'residential_remains':
        if (not years or max(years) < 2000 or _ROAD_ONLY.search(title)
                or not _MARKERS[kind].search(caption)):
            return 0
    elif kind == 'modern':
        if not years or max(years) < 2000:
            return 0
        if _STREET.search(req.get('quote') or ''):
            if not _MARKERS['street'].search(caption) or re.search(r'\b(?:trench|mineshaft|roadcut)\b', title, re.I):
                return 0
    elif kind == 'place':
        if not _MARKERS[kind].search(caption) and not any(_contains(name, title) for name in subject):
            return 0
    elif kind == 'coal_detail':
        specimen = re.match(r'\s*(?:english:\s*)?(?:anthracite|bituminous coal|coal (?:sample|lump|piece))\b',
                            description, re.I)
        if not (_MARKERS[kind].search(title) or specimen):
            return 0
        if 'anthracite' in (req.get('mandatory_details') or ()) or _ANTHRACITE.search(req.get('quote') or ''):
            if not _contains('anthracite', caption) or re.search(r'\bsemi[ -]?anthracite\b', caption, re.I):
                return 0
    elif not _MARKERS[kind].search(caption) or (kind == 'map' and period and not years):
        return 0

    # Prefer an actual named place over a neutral detail or generic diagram.
    score = .68 if kind in ('diagram', 'coal_detail') else .80
    return score + (.10 if _MARKERS[kind].search(title) else 0) + (.05 if years else 0)


def verification_requirement(requirement, source=None):
    """Verify the requested documentary medium instead of reenacting the narration."""
    result = normalize_requirement(requirement)
    subject = result.get('location') or next(iter(result.get('subject_entities') or ()), '')
    medium = {
        'map': 'Географическая карта или топографический план указанного места.',
        'mine_map': 'Документальный план подземных выработок указанного места.',
        'diagram': 'Наглядный технический разрез или пояснительная схема указанного объекта.',
        'archive': 'Подлинный архивный вид или исторический снимок указанного места.',
        'modern': 'Современный документальный фотоснимок указанного места.',
        'archive_settlement': 'Архивный вид жилого поселения. В кадре видны дома, улица среди застройки или общественное здание.',
        'residential_remains': 'Пустая жилая улица, тротуар или переулок среди бывшей застройки. Не шоссе, панорама или шахтная траншея.',
        'aerial': 'Общий вид с высоты на указанное место.',
        'detail': 'Крупный план архитектуры или материала указанного места.',
        'place': 'Документальный вид указанного места.',
        'street': 'Реальная улица или дорога указанного места.',
        'abandoned': 'Документальный вид опустевших улиц или участков указанного места.',
        'incident': 'Документальный кадр происшествия или его видимых последствий в указанном месте.',
        'coal_detail': 'Иллюстративный крупный план образца угля или антрацита.',
    }.get(result.get('action'))
    if not medium:
        return result
    result['quote'] = medium
    if source and result.get('location') and metadata_relevance(source, result):
        # Metadata establishes geography and dating. The local model still
        # checks that the original pixels show the requested type of scene.
        result['subject_entities'] = []
        result.pop('subject_entities_json', None)
        result['quote'] += (' Место и эпоха подтверждены в карточке источника. '
                            'Проверяй по кадру композицию и видимые объекты. Географические подписи не обязательны.')
    else:
        result['quote'] += f' Тема или место: {subject}.'
        if result.get('period'):
            result['quote'] += f" Указанный в сценарии год: {result['period']}."
    return result


def collect(commons, requirements, cancellation, progress, excluded=()):
    groups = query_groups(requirements)
    results, errors = {}, set()
    done = 0

    def fetch(query):
        response = commons.search(query=query, filters={'per_page': 18, 'include_rendered_svg': True},
                                  cancellation=cancellation)
        if response.get('ok') is False:
            raise ValueError('Wikimedia Commons не ответил.')
        return response.get('items', [])

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(fetch, query): query for query in groups if not cancellation.is_set()}
        for future in as_completed(futures):
            query = futures[future]
            if cancellation.is_set():
                for pending in futures:
                    pending.cancel()
                return {}, done, errors
            try:
                results[query] = future.result()
            except Exception:
                errors.add('commons')
            done += 1
            progress(done, len(groups), query)

    if groups and not results and errors:
        from ..domain import DomainError
        raise DomainError('Wikimedia Commons не ответил на запросы. Повторите поиск позже.', 502)

    edges = []
    for query, rows in groups.items():
        for req in rows:
            for item in results.get(query, ()):
                source = item.get('canonical_source_id') or f"commons:photo:{item.get('external_id')}"
                if source in excluded or not item.get('external_id'):
                    continue
                score = metadata_relevance(item, req)
                if score:
                    edges.append((-score, req['start_ms'], req['id'], source, item))
    found, used = defaultdict(list), set()
    for score, _, rid, source, item in sorted(edges, key=lambda row: row[:4]):
        if source in used or len(found[rid]) >= 2:
            continue
        used.add(source)
        found[rid].append(dict(item, scenario_relevance=-score))
    return dict(found), done, errors
