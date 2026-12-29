"""Prepare exact-source continuity for local text storyboard drafts."""

from bisect import bisect_left, bisect_right
import re

from .entity_identity import gender, mentions, presence_kind
from .script_analysis.visual_context import PlaceIndex, is_context_person, period, visual_status, visual_text, visual_units
from .script_analysis.storyboard import WORDS, lemma, tokens

VERSION = 'episode-continuity/3'

SHIFT = re.compile(
    r'^\s*(?:в это время|тем временем|спустя|позднее|годы спустя|теперь (?:верн|останов|мы)|'
    r'в другом месте|перенес[её]мся|верн[её]мся|в (?:книге|сериале|экранизации)\b|'
    r'meanwhile|(?:\w+ )?years later|later that|elsewhere|back (?:in|to)|in the (?:book|series))\b', re.I)
RETURN = re.compile(r'^\s*(?:верн[её]мся|снова у|back to|return to)', re.I)
PRONOUN = re.compile(
    r'(?<!\w)(она|её|ее|ей|неё|ней|он|его|ему|него|ним|she|her|he|him|his)(?!\w)', re.I)
ROLE = {
    'заключённый': 'masc', 'заключенный': 'masc', 'узник': 'masc', 'пленник': 'masc',
    'девочка': 'femn', 'героиня': 'femn', 'пленница': 'femn', 'девушка': 'femn',
}
FEMININE = {'она', 'её', 'ее', 'ей', 'неё', 'ней', 'she', 'her'}
DISCUSSION = re.compile(r'\b(?:вспомни\w*|память о|истори\w* о|вопрос|задним числом|for the reader|in hindsight)\b', re.I)
TOPIC_BRIDGE = re.compile(
    r'\b(?:право|решени\w*|выбор\w*|поступ\w*|обещани\w*|героин\w*|узник\w*|'
    r'заключ[её]нн\w*|плен\w*|choice|decision|promise|prisoner|captive)\b', re.I)
ABSTRACT_OBJECT = re.compile(
    r'\b(?:вещ[ьи]\w*|предмет\w*|реликви\w*|сокровищ\w*|artifact\w*|relic\w*|heirloom\w*|'
    r'object\w*|treasure\w*|item\w*)\b', re.I)
OBJECT_ACTION = re.compile(
    r'\b(?:забрал\w*|дар(?:ит|ил\w*)|получ\w*|переда(?:л\w*|ёт|ет)|прода\w*|'
    r'украл\w*|наш[её]л|нашла|вынес\w*|разбил\w*|сломал\w*|раскол\w*|'
    r'gave|gives|hands?|receiv\w*|takes?|stole|s[eo]ll\w*|broke|breaks?|cracked|opens?)\b', re.I)
TRANSFER = re.compile(r'\b(?:дар(?:ит|ил\w*)|переда(?:л\w*|ёт|ет)|gave|gives|hands?)\b', re.I)
ACQUIRE = re.compile(r'\b(?:получ\w*|забрал\w*|украл\w*|наш[её]л|нашла|received?|takes?|stole|found)\b', re.I)
STATES = {
    'damaged': re.compile(r'\b(?:разбил\w*|сломал\w*|разбит\w*|расколол\w*|broken|broke|breaks?|cracked)\b', re.I),
    'destroyed': re.compile(r'\b(?:уничтожил\w*|сожг[лё]\w*|destroyed|burned up)\b', re.I),
    'intact': re.compile(r'\b(?:цел[ыаое]\w*|intact|undamaged)\b', re.I),
    'lost': re.compile(r'\b(?:потерял\w*|пропал\w*|исчезл\w*|lost|vanished)\b', re.I),
}
CUSTODY_PLACE = re.compile(r'\b(?:в плену|в неволе|in captivity|in custody)\b', re.I)
SALE = re.compile(r'\b(?:продаж\w*|продал\w*|прода[её]т|проданы|sold|sale of|sells?)\b', re.I)
TRAVEL_CUSTODY = re.compile(r'\b(?:везли|вез[её]т|везут|отряд\w*|конво\w*|escort\w*|transport\w*)\b', re.I)
CUSTODY = re.compile(r'\b(?:заключ[её]нн\w*|узник\w*|пленник\w*|prisoner\w*|captive\w*)\b', re.I)
FANTASY = re.compile(r'\b(?:фэнтези|fantasy)\b', re.I)
PREINDUSTRIAL = re.compile(r'\b(?:доспех\w*|кольчуг\w*|меч\w*|арбалет\w*|armor|armour|swords?|crossbow)\b', re.I)

COUNTS = {'один': 1, 'одна': 1, 'одно': 1, 'one': 1, 'два': 2, 'две': 2, 'три': 3, 'четыре': 4, 'пять': 5, 'шесть': 6,
          'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6}
COUNTED = re.compile(r'\b(' + '|'.join(COUNTS) + r'|[1-9])\s+([^\W_]+)(?:\s+([^\W_]+))?', re.I)
ABSTRACT_NOUNS = {'жизнь', 'год', 'день', 'век', 'раз', 'человек', 'люди', 'цель', 'слой',
                  'причина', 'вопрос', 'прочтение', 'слово', 'история', 'город', 'случай',
                  'способ', 'вариант', 'выбор', 'версия', 'поколение', 'путь', 'месяц',
                  'years', 'days', 'people', 'ways', 'reasons', 'times', 'stories', 'choices',
                  'day', 'year', 'time', 'way', 'reason', 'story', 'choice', 'another', 'покупатель', 'огонь'}
EN_MODIFIERS = {'brass', 'silver', 'iron', 'wooden', 'gold', 'golden', 'old', 'strange', 'matching', 'ceramic', 'sealed'}
GENERIC_PLACES = {'', 'обстановка по исходному фрагменту', 'unknown', 'unspecified'}
FRAMING = (
    'Wide establishing view with the subject off centre and visible surroundings.',
    'Medium side view at subject height, with a different foreground.',
    'Tight view on the source-relevant gesture, expression or material; retain identifying features.',
    'Reverse three-quarter view with a different depth arrangement and subject placement.',
)
MANUAL_OBJECT_VIEW = (
    (re.compile(r'\b(?:верхн\w* ракурс|сверху|overhead|top[- ]down)\b', re.I),
     'Place the lens directly above the group, looking perpendicularly down. Use a different crop from the reference.'),
    (re.compile(r'\b(?:низк\w* ракурс|снизу|low angle|low lateral)\b', re.I),
     'Place the lens near the supporting surface. Separate the silhouettes across the foreground and depth.'),
    (re.compile(r'\b(?:крупн\w* (?:предметн\w* )?план|close[- ]up|tight view)\b', re.I),
     'Fill the foreground with the subjects and crop the surroundings. Keep the whole set countable.'),
    (re.compile(r'\b(?:три четверти|three[- ]quarter)\b', re.I),
     'Use an oblique view from the specified side. Preserve depth cues and include the surroundings called for in the direction.'),
)
OBJECT_FRAMING = (
    'Wide oblique view; show the full group and the space around it, placed off centre.',
    'Low lateral view along the group; separate the silhouettes in depth.',
    'Overhead view; frame the existing arrangement as distinct silhouettes across the image.',
    'Close reverse three-quarter view; emphasize surface texture and leave every item individually countable.',
)


def verified(story, value):
    a, b, quote = value.get('start'), value.get('end'), value.get('quote')
    if type(a) is int and type(b) is int and 0 <= a < b <= len(story) and story[a:b] == quote:
        return {'start': a, 'end': b, 'quote': quote}
    return None


def eligible(data):
    return ((data.get('storyboard_frame') or {}).get('interpretation_status') == 'source_bound_draft'
            and not any(data.get(key) for key in ('visual_content', 'prompt_import', 'frame_cast', 'forgotten_cities_prompt_contract')))


def _object_noun(word):
    key = lemma(word.casefold())
    if key.isascii():
        if key.endswith('ies') and len(key) > 4:
            return key[:-3] + 'y'
        if key.endswith(('ches', 'shes', 'xes', 'ses')) and len(key) > 4:
            return key[:-2]
        if key.endswith('s') and not key.endswith('ss') and len(key) > 3:
            return key[:-1]
    return key


def _counted(text):
    from .named_event_coverage import _morph

    morph = _morph()
    for match in COUNTED.finditer(text):
        raw = match[2]
        next_word = match[3]
        if re.search(r'[а-яё]', raw, re.I):
            parses = morph.parse(raw) if morph else ()
            if next_word and parses and parses[0].tag.POS in ('ADJF', 'PRTF'):
                raw = next_word
                parses = morph.parse(raw)
            if not parses or not any(p.tag.POS == 'NOUN' and p.tag.animacy == 'inan' for p in parses[:3]):
                continue
        else:
            if next_word and raw.casefold() in EN_MODIFIERS:
                raw = next_word
            if COUNTS.get(match[1].casefold(), match[1]) not in (1, '1') and not raw.casefold().endswith('s'):
                continue
        key = _object_noun(raw)
        if raw.casefold() not in ABSTRACT_NOUNS and key not in ABSTRACT_NOUNS:
            stop = match.end(3 if raw == next_word else 2)
            number = int(match[1]) if match[1].isdigit() else COUNTS[match[1].casefold()]
            yield key, number, match.start(), stop


def _sentence(sentence, cast, locations, catalog_props, previous_text=''):
    text = sentence.text
    start = sentence.start

    def span(a=0, b=len(text)):
        return {'start': start + a, 'end': start + b, 'quote': text[a:b]}

    mode = visual_status(text)
    physical = '' if mode == 'hypothetical' else visual_text(text, mode)
    explicit_place = CUSTODY_PLACE.search(physical)
    named = []
    for identity, a, b in mentions(text, cast):
        kind = presence_kind(text, a, b)
        if (mode == 'hypothetical' or a >= len(physical.rstrip()) or is_context_person(text,a)
                or re.search(r'\b(?:имя|name of)\s+(?:самого\s+|самой\s+)?$', text[:a], re.I)):
            kind = 'mentioned'
        named.append((identity, kind, span(a,b)))
    place=locations.find(text,start,mode,previous_text)
    words=list(WORDS.finditer(physical))
    era=period(physical,start)
    object_mentions = list(_counted(text))
    used_keys = {key for key, *_ in object_mentions}
    for label in catalog_props:
        if not label:
            continue
        for i, word in enumerate(words):
            key = _object_noun(word.group())
            if key in used_keys:
                continue
            if tuple(_object_noun(term.group()) for term in words[i:i + len(label)]) == label:
                end = words[i + len(label) - 1].end()
                object_mentions.append((_object_noun(words[i + len(label) - 1].group()), 1, word.start(), end))
                break
    return {'source': span(), 'named': named, 'visual': physical.strip(),
            'mode': mode, 'shift': bool(SHIFT.match(text)),
            'place': place or (('the established place of captivity', span(*explicit_place.span()))
                               if explicit_place else None),
            'era': era, 'words': {_object_noun(word.group()) for word in WORDS.finditer(text)},
            'objects': object_mentions}



def _object_clues(rows):
    """Look ahead only across a short explanatory passage to name its referent."""
    mentions_by_key = {}
    for index, row in enumerate(rows):
        for key, count, a, b in row['objects']:
            mentions_by_key.setdefault(key, []).append((index, count, row['source']['quote'][a:b]))
    labels = {}
    for key, entries in mentions_by_key.items():
        for index, count, label in entries:
            if index not in labels:
                # A near restatement can make a vague group label concrete. A
                # later action or owner still needs its own evidence.
                alternates = [(i, other) for i, n, other in entries if index < i <= index + 30 and n == count
                              and re.search(r'\b(?:необычн\w*|странн\w*|strange|unusual)\b', label, re.I)
                              and not re.search(r'\b(?:необычн\w*|странн\w*|strange|unusual)\b', other, re.I)
]
                descriptor_index, descriptor = alternates[0] if alternates else (index, label)
                labels[index] = (key, count, label, descriptor, rows[descriptor_index]['source'])
    return labels


def _recipient(row, cast, verb):
    from .named_event_coverage import _morph

    text = row['visual']
    morph = _morph()
    later = []
    for index, kind, evidence in row['named']:
        start = evidence['start'] - row['source']['start']
        if kind != 'physical' or start <= verb.end():
            continue
        if re.search(r'\bto\s*$', text[:start], re.I):
            return cast[index]['name']
        first = WORDS.search(evidence['quote'])
        if first and morph and any(p.tag.case == 'datv' for p in morph.parse(first.group())[:2]):
            return cast[index]['name']
        later.append(index)
    if len(set(later)) == 1:
        recipient = next(evidence for i, _, evidence in row['named']
                         if i == later[0] and evidence['start'] >= row['source']['start'] + verb.end())
        tail = row['source']['quote'][recipient['end'] - row['source']['start']:]
        if verb[0].casefold() in ('gave', 'gives', 'hand', 'hands') or list(_counted(tail)):
            return cast[later[0]]['name']
    return None


def _object_predicate(text, match, artifact):
    start = max(text.rfind(mark, 0, match.start()) for mark in ('.', ';', ':')) + 1
    if re.search(r'\b(?:не|not|never|мог\w*|если|could|would)\b', text[start:match.start()], re.I):
        return False
    if match[0].casefold().startswith(('исчез', 'vanish')) and re.search(
            r'\b(?:и|and)\s*$', text[start:match.start()], re.I):
        # The conjunction retains the subject of the preceding action.
        # Its object does not inherit an intransitive disappearance.
        return False
    stop = re.search(r'[.;:]', text[match.end():])
    stop = match.end() + stop.start() if stop else len(text)
    noun = artifact['id'].split(':', 1)[1]
    return any(_object_noun(word.group()) == noun for word in WORDS.finditer(text[start:stop]))


def _episode(story, rows, cast, fantasy_era):
    genders = [gender(person) for person in cast]
    labels = _object_clues(rows)
    focus = []
    recent = []
    place = era = None
    objects = {}
    owned_objects = {}
    segment = rows[0]['source']['start']
    custody = False

    for index, row in enumerate(rows):
        src = row['source']
        text = src['quote']
        before = rows[index - 1]['source']['end'] if index else src['start']
        paragraph = bool(re.search(r'\n[ \t\r]*\n', story[before:src['start']]))
        if row['shift'] or paragraph:
            segment = src['start']
            place = era = None
            custody = False
            if row['shift']:
                focus = []
                recent = []
                objects.clear()
        modern = bool(row['era'] and row['era'].get('layer') in ('modern','research'))
        if modern and (not era or era.get('layer') != row['era']['layer']):
            place = None
            segment = src['start']
            focus = []
            recent = []
        names = {i: evidence for i, kind, evidence in row['named'] if kind == 'physical'}
        if row['shift'] and RETURN.search(text):
            owners = {cast[i]['name'] for i in names}
            for key, owner in owned_objects:
                if owner in owners:
                    objects[key] = owned_objects[key, owner]
        mentioned = {i: evidence for i, kind, evidence in row['named'] if kind != 'physical' and i not in names}
        depicted = [i for i, kind, _ in row['named'] if kind == 'depicted' and i not in names]
        cues = []
        action_text = row['visual']
        for match in PRONOUN.finditer(action_text):
            key = match[0].casefold()
            prefix = action_text[:match.start()]
            tail = action_text[match.end():]
            if is_context_person(action_text,match.start()) or (
                key in ('его','её','ее','his','her') and
                re.match(r'\s+(?:поездк\w*|рассказ\w*|записк\w*|имен\w*|journey|account|notes|name)\b',tail,re.I)
            ):
                continue
            if re.search(r'\b(?:поступ\w*|правил\w*|предмет\w*|сундук\w*)\b', prefix, re.I) and key in ('он', 'его'):
                continue
            if match.start() > 85 or re.search(r'[.!?;]', action_text[:match.start()]):
                break
            cues.append((('femn' if key in FEMININE else 'masc'), match.span()))
        for match in WORDS.finditer(action_text):
            role = ROLE.get(lemma(match[0].casefold())) or ROLE.get(match[0].casefold())
            if role:
                cues.append((role, match.span()))
        issue = []
        for wanted, (a, b) in cues:
            if any(genders[i] == wanted for i in names):
                continue
            # Prefer the closest grounded event with a compatible participant.
            candidates = [i for i in focus if genders[i] == wanted and i not in mentioned]
            if not candidates:
                for _, prior in reversed(recent):
                    candidates = [i for i in prior if genders[i] == wanted and i not in mentioned]
                    if candidates:
                        break
            if not candidates and not modern:
                for later in rows[index + 1:index + 4]:
                    if later['shift'] or (later['era'] and later['era'].get('layer') in ('modern','research')) or re.search(r'\n[ \t\r]*\n', story[src['end']:later['source']['start']]):
                        break
                    candidates = list(dict.fromkeys(i for i, kind, _ in later['named']
                                                    if kind == 'physical' and i not in mentioned and genders[i] == wanted))
                    if candidates:
                        break
            if len(candidates) == 1:
                names[candidates[0]] = {'start': src['start'] + a, 'end': src['start'] + b,
                                         'quote': text[a:b]}
            elif len(candidates) > 1:
                issue.append({'code': 'ambiguous_participant', 'evidence': src,
                              'candidates': [cast[i]['name'] for i in candidates]})
        visible = list(names)
        explicit_start = min((evidence['start'] - src['start'] for _, _, evidence in row['named']), default=len(text))
        pronoun = PRONOUN.search(action_text)
        if (pronoun and pronoun.start() < explicit_start
                and pronoun[0].casefold() in ('он', 'она', 'he', 'she')):
            expected = 'femn' if pronoun[0].casefold() in FEMININE else 'masc'
            visible.sort(key=lambda i: genders[i] != expected)
        if not visible and focus and TOPIC_BRIDGE.search(text) and (row['mode'] != 'event' or DISCUSSION.search(text)):
            visible = [i for i in focus[:1] if i not in mentioned]
        if not visible and row['mode'] == 'hypothetical' and TOPIC_BRIDGE.search(text) and len(mentioned) == 1:
            # An explicit question about the active subject can hold on their
            # actual situation while the imagined choice stays offscreen.
            subject = next(iter(mentioned))
            if subject in focus:
                visible = [subject]
        if visible and row['mode'] in ('event', 'reported') and names:
            focus = visible
            recent.append((index, visible))
        recent = [(i, group) for i, group in recent if i >= index - 4]
        if row['place'] and not DISCUSSION.search(text):
            if place and place[0] != row['place'][0]:
                segment = src['start']
            place = row['place']
        if row['era']:
            if era and era['name'] != row['era']['name']:
                segment = src['start']
                if era.get('layer') in ('modern','research') and row['era'].get('layer')=='historical':
                    place = row['place']
            era = row['era']
        following = [r for r in rows[index + 1:index + 4]
                     if not r['shift'] and not re.search(r'\n[ \t\r]*\n', story[src['end']:r['source']['start']])]
        if not place and visible and (TOPIC_BRIDGE.search(text) or row['mode'] == 'comparison'):
            for other in following:
                if other['place'] and not DISCUSSION.search(other['source']['quote']):
                    place = other['place']
                    break

        object_row = labels.get(index)
        object_index = index
        if not object_row and ABSTRACT_OBJECT.search(text):
            for j in range(index + 1, min(len(rows), index + 4)):
                if rows[j]['shift'] or re.search(r'\n[ \t\r]*\n', story[src['end']:rows[j]['source']['start']]):
                    break
                if j in labels:
                    object_row, object_index = labels[j], j
                    break
        artifact = None
        if object_row:
            key, count, _, label, label_evidence = object_row
            evidence = rows[object_index]['source']
            artifact = objects.get(key)
            if artifact and object_row[2] == label and len(label.split()) < len(artifact['name'].split()):
                label = artifact['name']
            visible_names = [cast[i]['name'] for i in visible]
            event = row['mode'] == 'event' and object_index == index
            acquire = event and ACQUIRE.search(text)
            transfer = event and TRANSFER.search(text)
            owned_by = None
            if acquire and visible_names:
                owned_by = visible_names[0]
            if transfer:
                owned_by = _recipient(row, cast, transfer)
            if not artifact or (owned_by and artifact.get('owner') != owned_by and not transfer):
                if artifact and artifact['count'] == count and len(label.split()) < len(artifact['name'].split()):
                    label = artifact['name']
                artifact = {'id': f"{evidence['start']}:{key}", 'name': label, 'count': count,
                            'evidence': evidence, 'label_evidence': label_evidence, 'state': '', 'owner': None}
            if artifact['count'] != count and event:
                artifact = {**artifact, 'id': f"{evidence['start']}:{key}", 'count': count,
                            'name': label, 'evidence': evidence, 'label_evidence': label_evidence, 'owner': None}
            if owned_by:
                if artifact['owner'] and artifact['owner'] != owned_by:
                    owned_objects.pop((key, artifact['owner']), None)
                artifact = {**artifact, 'owner': owned_by, 'owner_evidence': src}
            objects[key] = artifact
        else:
            matches = [obj for key, obj in objects.items() if key in row['words']]
            if len(matches) == 1:
                artifact = matches[0]
        if artifact and row['mode'] == 'event':
            if transfer := TRANSFER.search(action_text):
                if owner := _recipient(row, cast, transfer):
                    artifact = {**artifact, 'owner': owner, 'owner_evidence': src}
            for state, pattern in STATES.items():
                match = pattern.search(action_text)
                if match and _object_predicate(action_text, match, artifact):
                    artifact = {**artifact, 'state': state, 'state_evidence': src}
                    break
            if SALE.search(action_text) and artifact.get('owner') and not re.search(
                    r'\b(?:возможн\w*|попыт\w*|не|might|could|not)\b', action_text, re.I):
                artifact = {**artifact, 'owner': None, 'owner_evidence': src}
            for key, obj in list(objects.items()):
                if obj['id'] != artifact['id']:
                    continue
                if obj.get('owner') and obj.get('owner') != artifact['owner']:
                    owned_objects.pop((key, obj['owner']), None)
                objects[key] = artifact
                if artifact['owner']:
                    owned_objects[key, artifact['owner']] = artifact

        travel = TRAVEL_CUSTODY.search(action_text)
        detained = CUSTODY.search(action_text)
        if detained or any(CUSTODY.search(r['visual']) for r in following):
            custody = custody or bool(visible and (travel or
                                      any(TRAVEL_CUSTODY.search(r['visual']) for r in following)))
        rescue = re.search(r'\b(?:спас\w*|освобод\w*|rescued?|freed?)\b', action_text, re.I)
        convoy = custody and (travel or detained) and not rescue
        if rescue:
            custody = False
        setting = era or fantasy_era
        row.update(segment=segment, focus=focus[:1], visible=visible, cast_reset=modern,
                   participants=[{'name': cast[i]['name'], 'evidence': names.get(i)} for i in visible],
                   mentioned=list(mentioned), depicted=depicted, issues=issue, artifact=artifact,
                   physical_place=place, period=setting, convoy=bool(convoy))


def prepare(project, scenes):
    story = project['story']
    catalog = project.get('characters') or []
    locations = PlaceIndex(project.get('locations', ()))
    catalog_props = {tuple(_object_noun(word.group()) for word in WORDS.finditer(item['name'])): item['name']
                     for item in project.get('props', ()) if item.get('name')}
    metadata = project.get('analysis_metadata') or {}
    episodes = ((metadata.get('diagnostics') or {}).get('storyboard') or {}).get('semantic_episodes') or []
    if not episodes or not any(eligible(scene.get('data', scene)) for scene in scenes):
        return {}
    fantasy_era = None
    if FANTASY.search(project.get('world') or '') and (evidence := PREINDUSTRIAL.search(story)):
        fantasy_era = {'name': 'preindustrial fantasy material culture',
                       'evidence': {'start': evidence.start(), 'end': evidence.end(), 'quote': evidence[0]}}
    sentences = list(visual_units(story))
    starts = [sentence.start for sentence in sentences]
    rows = {}
    prepared = {}
    for item in scenes:
        data = item.get('data', item)
        if not eligible(data):
            continue
        source = verified(story, {'start': data.get('source_start'), 'end': data.get('source_end'),
                                  'quote': data.get('source_quote')})
        if not source:
            continue
        number = data['storyboard_frame'].get('semantic_episode')
        episode = episodes[number - 1] if type(number) is int and 1 <= number <= len(episodes) else {}
        bounds = verified(story, {'start': episode.get('source_start'), 'end': episode.get('source_end'),
                                  'quote': episode.get('source_quote')})
        if not bounds or not bounds['start'] <= source['start'] < source['end'] <= bounds['end']:
            continue
        if number not in rows:
            start = bisect_left(starts, bounds['start'])
            stop = bisect_left(starts, bounds['end'])
            group = []
            previous = None
            for sentence in sentences[start:stop]:
                if sentence.stop > bounds['end']:
                    break
                adjacent = previous and not re.search(r'\n\s*\n',story[previous.stop:sentence.start])
                group.append(_sentence(sentence,catalog,locations,catalog_props,previous.text if adjacent else ''))
                previous = sentence
            if group:
                _episode(story, group, catalog, fantasy_era)
            rows[number] = (start, group)
        start, group = rows[number]
        first = max(start, bisect_right(starts, source['start']) - 1)
        last = bisect_left(starts, source['end'])
        selected = group[first - start:last - start] if last > first else []
        if not selected:
            continue
        leader = max(selected, key=lambda row: min(source['end'], row['source']['end']) - max(source['start'], row['source']['start']))
        if any(row['cast_reset'] for row in selected) and any(not row['cast_reset'] for row in selected):
            selected = [leader]
        artifact = leader['artifact'] or next((row['artifact'] for row in selected if row['artifact']), None)
        if artifact:
            for label, name in catalog_props.items():
                terms = tuple(_object_noun(word.group()) for word in WORDS.finditer(artifact['name']))
                if terms and label and terms[-len(label):] == label:
                    artifact = {**artifact, 'catalog_name': name}
                    break
        declared = set(data.get('characters') or ())
        visual = list(dict.fromkeys(i for row in selected for i in row['visible']))
        if any(row['mode'] == 'comparison' for row in selected) and not visual:
            visual = [i for i in leader['focus'] if i not in leader['mentioned']]
        # Retain saved cast for eligible literal events, except when the exact
        # sentence classifies that identity as mentioned or depicted.
        excluded = {i for row in selected for i in row['mentioned'] + row['depicted']} - set(visual)
        if all(row['mode'] == 'event' and not row['cast_reset'] for row in selected):
            visual.extend(i for i, person in enumerate(catalog)
                          if person['name'] in declared and i not in excluded and i not in visual)
        cast_rows = [{k: catalog[i].get(k) for k in ('id', 'cast_id', 'name', 'entity_type')} for i in visual]
        status = next((row['mode'] for row in selected if row['mode'] != 'event'), 'event')
        action = []
        for row in selected:
            if row['mode'] == 'hypothetical':
                continue
            a = max(0, source['start'] - row['source']['start'])
            b = source['end'] - row['source']['start']
            # Read the complete sentence for a dependent fragment. For ordinary
            # cuts use the local words, preserving the distinct beat of each cut.
            piece = row['visual'][a:b].strip(' ,') if row['mode'] == 'event' else row['visual']
            if (row['cast_reset'] and re.match(r'^(?:котор\w*|who|which)\b',piece,re.I)
                    and (main := re.split(r',\s*(?:котор\w*|who|which)\b',row['visual'],maxsplit=1,flags=re.I)[0])):
                piece = main
            if piece:
                action.append(piece)
        continuity = {i: evidence for row in selected for i, _, evidence in row['named']}
        previous_subject = catalog[leader['focus'][0]]['name'] if leader['focus'] else None
        for row in selected:
            for person in row['participants']:
                if person['evidence']:
                    continuity[person['name']] = person['evidence']
        position = item.get('position') or data['storyboard_frame']['position']
        framing = OBJECT_FRAMING if artifact and not visual else FRAMING
        issues = [issue for row in selected for issue in row['issues']]
        if status == 'hypothetical' and not visual and not artifact:
            issues.append({'code': 'no_literal_action', 'evidence': source})
        prepared[item.get('id', position)] = {
            'version': VERSION, 'source': source, 'episode': number, 'segment': leader['segment'],
            'narrative_subject': [cast_rows[0]['name']] if cast_rows else [previous_subject] if previous_subject else [],
            'participants': cast_rows,
            'participant_evidence': {p['name']: continuity.get(p['name']) or continuity.get(i)
                                     for i, p in zip(visual, cast_rows)},
            'mentioned': [catalog[i]['name'] for i in sorted(excluded)],
            'depicted': [catalog[i]['name'] for i in leader['depicted']],
            'status': status, 'action': ' '.join(action), 'composition': framing[(position - 1) % len(framing)],
            'place': leader['physical_place'] or next((row['physical_place'] for row in selected if row['physical_place']), None),
            'era': leader['period'] or next((row['period'] for row in selected if row['period']), None),
            'artifact': artifact,
            'convoy': any(row['convoy'] for row in selected),
            'issues': issues,
        }
    return prepared


def project_data(data, facts, manual_fields=()):
    if not facts:
        return data
    result = {**data, 'episode_continuity': facts}
    manual = set(manual_fields)
    protected = any(data.get(key) for key in ('manual_prompt', 'composition', 'audit_visual_direction'))
    cast_rows = facts['participants']
    if not protected and not manual.intersection({'characters', 'character_ids', 'cast', 'visible_people'}):
        names = [p['name'] for p in cast_rows]
        visible_people = sum(p['entity_type'] in ('human', None) for p in cast_rows)
        population = 'scene_participants' if visible_people else 'source_unspecified'
        if facts['artifact'] and not visible_people:
            population = 'object_only'
        ids = [p['cast_id'] or p['id'] for p in cast_rows]
        result.update(characters=names, character_ids=ids,
                      cast=[{'name': name, 'character_id': cid} for name, cid in zip(names, ids)],
                      mentioned_characters=facts['mentioned'],
                      visible_people=visible_people, raw_visible_people=visible_people,
                      population_policy=population,
                      wardrobe={name: (data.get('wardrobe') or {}).get(name, 'default') for name in names})
    if manual.intersection({'shot', 'frame_composition'}) or data.get('frame_composition_manual'):
        from .domain import DomainError
        from .frame_composition import instruction
        try:
            framing = instruction(data, compact=True) if data.get('frame_composition_manual') else data.get('shot')
            result['episode_continuity'] = {**facts, 'manual_framing': str(framing or '')}
        except DomainError as error:
            result['episode_continuity'] = {**facts, 'manual_error': str(error)}
    if manual.intersection({'location', 'location_ref', 'location_id'}):
        result['episode_continuity'] = {**result['episode_continuity'],
                                        'manual_place': data.get('location_ref') or data.get('location')}
    artifact = facts['artifact'] or {}
    name = artifact.get('catalog_name')
    if name and not protected and 'props' not in manual and artifact['state'] not in ('lost', 'destroyed'):
        props = data.get('props') or []
        if not any(isinstance(prop, dict) and prop.get('name') == name for prop in props):
            result['props'] = [*props, {'name': name, 'state': 'present', 'visible': True}]
    if not protected and not manual.intersection({'location', 'location_ref', 'location_id'}):
        name = facts['place'][0] if facts['place'] else ''
        result.update(location=name or 'Обстановка по исходному фрагменту', location_ref=name, location_id='')
    if not protected and not manual.intersection({'time','period','time_layer'}) and (era := facts.get('era')):
        result.update(period=era['name'], time=era['name'])
        if era.get('layer'):
            result['time_layer']={'modern':'modern_ruins','research':'modern_research','historical':'historical_reconstruction'}[era['layer']]
    return result


def direction(scene):
    """Produce visual instructions separately from the cited narration."""
    facts = scene['episode_continuity']
    manual = scene.get('manual_prompt') or scene.get('audit_visual_direction') or scene.get('composition')
    artifact = facts['artifact']
    people = scene.get('characters') or []
    lines = []
    if manual:
        lines.append('Editor direction: ' + str(manual))
        if artifact and not people:
            for pattern, implementation in MANUAL_OBJECT_VIEW:
                if pattern.search(manual):
                    lines.append('Camera implementation: ' + implementation)
                    break
    else:
        if facts['convoy']:
            lines.append('The named prisoner is held by the escort. Depict the phase stated in this beat. '
                         'Use period-appropriate clothing. Keep any unspecified means of transport outside the frame.')
        if artifact and not people and (facts['status'] == 'hypothetical' or not OBJECT_ACTION.search(facts['action'])):
            lines.append('Action: Observe the identified object group through the specified camera. Retain its current state.')
        elif facts['status'] == 'hypothetical':
            lines.append('Action: Hold on the established subject and its real surroundings. Do not enact the hypothetical event.')
        elif facts['status'] == 'comparison':
            lines.append('Action: Show the established subject facing the present situation. Do not literalize the comparison.')
        elif facts['action'].casefold().startswith(('задним числом', 'in hindsight')):
            lines.append('Action: Observe the established person in the situation under discussion. Keep the narrator and suggested choices offscreen.')
        elif facts['action']:
            lines.append('Action from the current beat: ' + facts['action'])
        if manual_framing := facts.get('manual_framing'):
            lines.append('Composition: ' + manual_framing)
        else:
            lines.append('Composition: ' + facts['composition'])
    if people:
        lines.append('Visible identities: ' + ', '.join(people) + '. Use the source roles and match corresponding portraits.')
    if facts['mentioned']:
        names = [name for name in facts['mentioned'] if name not in people]
        if names:
            lines.append('Mentioned only, out of the image: ' + ', '.join(names) + '.')
    if facts['status'] == 'reported':
        lines.append('Keep the reported event and its participants offscreen. '
                     'Show a reporting or reacting person only when the current action establishes one.')
    if facts['status'] == 'negated':
        lines.append('Keep explicitly denied events and encounters offscreen.')
    if facts.get('manual_place'):
        lines.append('Editor setting: ' + facts['manual_place'] + '.')
    elif facts['place']:
        if facts['place'][0] == 'the established place of captivity':
            lines.append('Keep the established surroundings. Captivity is the person\'s situation; '
                         'show a cell, bars, or restraints only if the source establishes them.')
        else:
            lines.append('Physical setting: ' + facts['place'][0] + '.')
    if facts['era']:
        lines.append('Period and material culture: ' + facts['era']['name'] + '.')
    period = (facts['era'] or {}).get('name', '').casefold()
    if re.search(r'preindustrial|medieval|доиндустриальн|средневеков', period):
        lines.append('Keep comparisons and abstract narration in the established story world. '
                     'Exclude trains, trams, railways, modern aircraft, motor vehicles, overhead electrical lines, '
                     'telephones, modern screens, modern street furniture, contemporary office clothing and industrial uniforms.')
    if artifact:
        label = f"{artifact['name']} (count {artifact['count']})"
        if artifact['state'] in ('lost', 'destroyed'):
            lines.append('Tracked object group: ' + label + '. Show only the source-supported consequence and any explicitly described remains.')
        else:
            lines.append('Required visible object group: ' + label + '. Preserve its recognizable form and material.')
        if artifact['owner']:
            lines.append(f"Current possession: {artifact['owner']}. Depict a transfer only if the current action establishes it.")
        if artifact['state']:
            lines.append('Established object state: ' + artifact['state'] + '.')
    return lines, facts.get('manual_error') or contradiction(scene, manual)


def contradiction(scene, text):
    """Check explicit incompatible instructions in the affected scene only."""
    if not isinstance(text, str) or not text:
        return None
    facts = scene['episode_continuity']
    artifact = facts['artifact']
    # An exclusion such as 'без поезда' is not a request to depict a train.
    clauses = re.split(r'[.!?;\n]', text)
    for clause in clauses:
        if re.search(r'\b(?:без|исключ\w*|не показыва\w*|no|without|exclude|do not show)\b', clause, re.I):
            continue
        era = facts['era']
        if era and re.search(r'preindustrial|medieval|доиндустриальн|средневеков', era['name'], re.I) and re.search(
                r'\b(?:трамва\w*|поезд\w*|железнодорож\w*|паровоз\w*|train|tram|railway|locomotive)\b', clause, re.I):
            return 'Ручная постановка добавляет рельсовый транспорт в доиндустриальный эпизод.'
        if artifact:
            keys = {_object_noun(word.group()) for word in WORDS.finditer(artifact['name'])}
            if any(key in keys and number != artifact['count'] for key, number, _, _ in _counted(clause)):
                return 'Количество значимых предметов в ручной постановке противоречит точной фразе сценария.'
            if artifact['state'] in ('intact', 'destroyed', 'damaged'):
                for state in ('intact', 'destroyed', 'damaged'):
                    opposite = STATES[state].search(clause)
                    if state != artifact['state'] and opposite and _object_predicate(clause, opposite, artifact):
                        return 'Ручная постановка меняет установленное сценарием состояние предмета.'
    return None


def reference_key(facts, scene):
    if not facts or scene.get('scene_continuity_reference') or facts['issues']:
        return None
    artifact = facts['artifact']
    if artifact:
        return ('artifact', facts['episode'], artifact['id'], artifact['count'],
                artifact['owner'], artifact['state'], tokens(artifact['name']))
    if facts['convoy'] and facts['participants']:
        return ('escort', facts['episode'], facts['segment'],
                facts['place'][0] if facts['place'] else None)
    return None
