"""Exact-source distinctions for unreviewed text storyboard drafts."""

from functools import lru_cache
import re

from razdel import sentenize
from razdel.substring import Substring

from ..entity_identity import reported_content, visual_reporting_action
from .storyboard import WORDS


_COMPARISON = re.compile(
    r'\b(?:сравни\w*|сопостав\w*|compare[sd]?)\b[^;.!?]*?\b(?:с|with|to)\s+(?=\S)'
    r'|\b(?:словно|будто|rather than|as if|like a|than a|похож\w*\s+на)\s+', re.I)
_DENIED = re.compile(
    r'\b(?:не\s+(?:означа\w*|доказыва\w*|следует\s+(?:считать|переносить)|было|произош\w*|'
    r'увид\w*|встрет\w*)|(?:does not|did not|never)\s+(?:mean|prove|see|meet|happen))\b', re.I)
_CONJECTURE = re.compile(
    r'\b(?:по\s+(?:сообщени\w*|предани\w*|легенд\w*)|в\s+изложении|'
    r'рассматрива\w*\s+как\s+верси\w*|не\s+установлен\w*|allegedly|according to legend)\b', re.I)
_MODAL = re.compile(
    r'^\s*(?:если\b|допустим|представим|if\b|suppose\b|imagine\b|what if\b)', re.I)
_COMPARATIVE_PERSON = re.compile(
    r'\b(?:спустя|через|больше|менее|после)\b[^;.!?]{0,60}\bпосле\s+$'
    r'|\b(?:после|до)\s+(?:поездк\w*|путешестви\w*|отъезд\w*|смерти|правлени\w*)'
    r'\s*(?:[А-ЯЁA-Z][\w-]+\s+)?$'
    r'|\b(?:котор\w*|кто|каким)\s+(?:\w+\s+){0,2}(?:мог\w*\s+вид[её]\w*|мог\w*|видел\w*|знал\w*)\s*$'
    r'|\bпосле того,\s*как\s+(?:\w+\s+){0,2}$'
    r'|\b(?:записк\w*|имя|память о)\s+$'
    r'|\b(?:сохранил\w*|процвета\w*|правлени\w*|в эпоху)[^;.!?]{0,55}\bпри\s+[^;.!?]*$'
    r'|\b(?:years? after|centur(?:y|ies) after|accounts? of|letters? from)\s+$', re.I)

# Unambiguous markers of the narrator's present. "Современники" are contemporaries of the past, not the present.
_MODERN = re.compile(
    r'\b(?:нынешн\w*|современн(?!ик)\w*|в наши дни|в настоящее время|'
    r'в\s+две\s+тысячи\s+\S+(?:\s+\S+){0,2}\s+год\w*|'
    r'20\d\d(?:[-–]\w+)?\s*(?:год\w*|гг?\.)|современност\w*|'
    r'present[- ]day|modern day|nowadays)\b', re.I)
# Relative words such as "сегодня" and "today" follow the narrative's own clock.
_HISTORIC = re.compile(
    r'\b(?:средневеков\w*|доиндустриальн\w*|индустриальн\w*|'
    r'(?:[IVXLCDM]+|\d+(?:st|nd|rd|th)?|'
    r'(?:двадцать\s+)?(?:перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|'
    r'одиннадцат|двенадцат|тринадцат|четырнадцат|пятнадцат|шестнадцат|семнадцат|'
    r'восемнадцат|девятнадцат|двадцат)\w*)\s+(?:век\w*|century)|'
    r'\b(?:1[0-8]\d\d)\s+(?:год\w*|г\.)|'
    r'средни[еих]\s+век\w*|Middle Ages|medieval|preindustrial|industrial era|ancient era)\b', re.I)
_RESEARCH = re.compile(
    r'\b(?:археолог\w*|исследовател\w*|excavat\w*|archaeolog\w*)'
    r'[^.;!?]{0,55}\b(?:наход\w*|документир\w*|изуч\w*|продолжа\w*|фиксиру\w*|'
    r'record\w*|study\w*|excavat\w*)\b', re.I)
_RUINS = re.compile(
    r'\b(?:нынешн\w+\s+(?:городищ\w*|руин\w*|остатк\w*)|'
    r'(?:река|river)\s+(?:уже|has already)\s+(?:уничтож\w*|ун[её]с\w*|damaged|eroded)|'
    r'(?:остал\w*|сохрани\w*)[^.;!?]{0,38}\b(?:слои земли|фрагмент\w*\s+стен|остатки фундаментов)|'
    r'(?:размыв\w*|разруша\w*)[^.;!?]{0,24}\bгородищ\w*|present[- ]day ruins)\b', re.I)
_TRANSITION = re.compile(
    r';\s+|,\s+(?=(?:хотя|а|но|while|but)\s+(?:сегодня|ныне|теперь|today|now)\b)', re.I)
_PLACE_PREP = re.compile(r'\b(?:в|во|на|у|под|около|возле|внутри|через|in|at|near|inside|across|по)\s+'
                        r'(?:(?:город\w*|сел\w*|район\w*|порт\w*|city of|village of)\s+)?$', re.I)
_ORIGIN = re.compile(r'\b(?:из|from)\s+(?:(?:город\w*|сел\w*|порт\w*|city of)\s+)?$', re.I)
_DEPART = re.compile(r'\b(?:отправи\w*|выеха\w*|выш\w*|уплы\w*|покину\w*|left|depart\w*)\b', re.I)
_ARRIVE = re.compile(
    r'\b(?:достиг\w*|добра\w*\s+до|прибы\w*|приеха\w*|подош\w*\s+к|вош\w*|reached|arrived|entered)\s+'
    r'(?:(?:в|на|at|in|the|город\w*|сел\w*)\s+){0,3}$', re.I)
_IN_PLACE = re.compile(
    r'\b(?:стоял\w*|располож\w*|начал\w*|разруш\w*|уничтож\w*|обруш\w*|'
    r'откры\w*|наход\w*|раскоп\w*|подня\w*|сохрани\w*|горит|горел\w*|stands?|burn\w*|'
    r'collapsed|lies|stood|excavat\w*)\b', re.I)
_CONTEXT_PLACE = re.compile(
    r'\b(?:изготов\w*|произвед\w*|сделан\w*|привез\w*|привёз\w*|издели\w*|'
    r'родом|родил\w*\s+и\s+вырос\w*|made|manufactur\w*|import\w*|origina\w*)\b[^;,.!?]{0,35}$'
    r'|\b(?:к|до|towards?|toward|route to|road to|рядом с|поблизости от|недалеко от|'
    r'связан\w* с|при|по дороге к|в эпоху|во владени\w*|дорог\w*\s+в|по пути в|road to)\s+(?:город\w*\s+|сел\w*\s+|the\s+)?$', re.I)
_REGIONAL = re.compile(r'\b(?:област\w*|поволжь\w*|владени\w*|орд[аы]\b|ханств\w*|'
                       r'провинц\w*|регион\w*|oblast|province|region|kingdom|empire)\b', re.I)
_REGION_DETAIL = re.compile(r'\b(?:располож\w*|находящ\w*|situated|located)\s+(?:в|на|in)\s*$', re.I)
_LOCAL_LANDMARK = re.compile(r'^\s*(?:сам\w*\s+)?(?:брод|переправ\w*|мост|bridge|ferry)\b', re.I)
_GOING = re.compile(r'\b(?:проход\w*|прош\w*|еха\w*|путешеств\w*|travel\w*|passed)\b',re.I)
_PATH_AREA = re.compile(r'\bпо\s+([А-ЯЁ][а-яё-]+)\b')
_BANK = re.compile(r'\b(?:у реки|на (?:другом |этом )?берегу(?: реки)?|on the riverbank)\b',re.I)
_ADJACENT = re.compile(
    r'^\s*(современн\w+\s+[^,;.!?]{1,62}?\s+и\s+(?:средневеков\w+|древн\w+)\s+'
    r'(?:городищ\w*|руин\w*|остатк\w*))\s+[^.;!?]{0,25}\bрядом\b',re.I)
_HYDRO_NAME = re.compile(r'^(?:река|озеро|river|lake)\s+(.+?)(?:\s*\(([^()]+)\))?$',re.I)
_DATE_RELATIVE = re.compile(r'\b(?:котор\w*|which)\s*$', re.I)
_STRUCTURE = re.compile(r'\b(?:город(?:а|ом)?|крепост\w*|городищ\w*|сооружени\w*|здани\w*|постройк\w*|укрепл\w*|'
                        r'центр\w*|храм\w*|мост\w*|башн\w*|fortress|city|tower|building|temple)\b',re.I)
_NAMED = re.compile(r'\b(?:называют|именуют|называл\w*|под (?:современным )?названием|известн\w* как|'
                    r'known as|named|called)\s+[«"“]?$',re.I)
_POSSESSIVE_SITE = re.compile(r'^\s*(?:его|её|ее|их)\s+(мавзолей|дворец|замок|усадьба|дом|башня)\b',re.I)


def visual_units(story):
    """Keep exact offsets when one narration sentence switches its visual action."""
    for sentence in sentenize(story):
        left = 0
        for match in _TRANSITION.finditer(sentence.text):
            right = match.start() + (1 if match[0].startswith(';') else 0)
            if right > left and WORDS.search(sentence.text[left:right]):
                yield Substring(sentence.start + left, sentence.start + right, sentence.text[left:right])
                left = match.end()
        if left < len(sentence.text):
            yield Substring(sentence.start + left, sentence.stop, sentence.text[left:])


def visual_status(text):
    if reported_content(text):
        return 'reported'
    if _COMPARISON.search(text):
        return 'comparison'
    if _DENIED.search(text):
        return 'negated'
    if _CONJECTURE.search(text):
        return 'reported'
    if _MODAL.match(text) or text.rstrip().endswith('?'):
        return 'hypothetical'
    return 'event'


def comparison_start(text):
    match = _COMPARISON.search(text)
    return match.end() if match else None


def visual_text(text, status):
    if status == 'reported':
        return visual_reporting_action(text) if reported_content(text) else ''
    if status == 'comparison' and (match := _COMPARISON.search(text)):
        if re.match(r'\b(?:сравни|сопостав|compare)',match[0],re.I):
            return re.sub(r'\b(?:с|with|to)\s*$', '', text[:match.end()], flags=re.I).rstrip(' ,')
        return text[:match.start()].rstrip(' ,')
    if status == 'negated' and (match := _DENIED.search(text)):
        return text[:match.start()].rstrip(' ,')
    return text


def is_context_person(text, start):
    prefix = text[:start]
    boundary = comparison_start(text)
    denied = _DENIED.search(text)
    return bool((boundary is not None and start >= boundary)
                or (denied and start >= denied.end())
                or _COMPARATIVE_PERSON.search(prefix))


def period(text, offset):
    def evidence(match, layer, name=None):
        return {'name': name or match[0], 'layer': layer, 'evidence': {
            'start': offset + match.start(), 'end': offset + match.end(), 'quote': match[0]}}
    if match := _MODERN.search(text):
        if not _DATE_RELATIVE.search(text[:match.start()]):
            return evidence(match, 'modern', 'present-day setting')
    if match := _RUINS.search(text):
        return evidence(match, 'modern', 'surviving remains after the historical event')
    if match := _RESEARCH.search(text):
        return evidence(match, 'research', 'archaeological research at the site')
    if match := _HISTORIC.search(text):
        return evidence(match, 'historical')
    return None


@lru_cache(maxsize=8192)
def _forms(word):
    from ..named_event_coverage import _morph
    morph = _morph()
    return tuple(dict.fromkeys([word, *(p.normal_form for p in morph.parse(word))])) if morph else (word,)


class PlaceIndex:
    def __init__(self, locations):
        self.labels = {}
        self.owned_sites = {}
        for item in locations:
            name = item.get('name') or ''
            parts = WORDS.findall(name)
            if len(parts)==2 and parts[1][0].isupper():
                self.owned_sites.setdefault(parts[0].casefold(), []).append((parts[1].casefold(),name))
            aliases = [name, *(item.get('aliases') or [])]
            if hydronym := _HYDRO_NAME.fullmatch(name):
                aliases.extend(part for part in hydronym.groups() if part)
            for alias in dict.fromkeys(aliases):
                if label := tuple(word.casefold() for word in WORDS.findall(alias)):
                    for first in _forms(label[0]):
                        self.labels.setdefault(first, []).append((label,name))

    def find(self, text, offset, status=None, previous_text=''):
        status = status or visual_status(text)
        # A contrast can retain its established subject. Its comparison operand
        # never supplies the setting, even when it contains a locative phrase.
        if status == 'hypothetical':
            return None
        if status == 'reported' and not reported_content(text):
            return None
        limit = len(text)
        if cuts := reported_content(text):
            limit = min(limit, cuts[0][0])
        if comparison := comparison_start(text):
            limit = min(limit, comparison)
        if denied := _DENIED.search(text):
            limit = min(limit, denied.start())
        physical = text[:limit]
        owned = _POSSESSIVE_SITE.match(physical)
        if owned and previous_text and visual_status(previous_text)=='event':
            owners = {w.casefold() for w in WORDS.findall(previous_text)}
            sites = {name for owner,name in self.owned_sites.get(owned[1].casefold(),()) if owner in owners}
            if len(sites)==1:
                return next(iter(sites)), {'start':offset+owned.start(),'end':offset+owned.end(),'quote':owned[0]}
        if match := re.match(r'нынешн\w+\s+(?:городищ\w*|руин\w*|остатк\w*)', physical.lstrip(),re.I):
            start = len(physical) - len(physical.lstrip()) + match.start()
            return match[0], {'start': offset + start, 'end': offset + start + len(match[0]), 'quote': match[0]}

        if match := _ADJACENT.match(physical):
            a,b=match.span(1)
            return match[1], {'start':offset+a,'end':offset+b,'quote':match[1]}

        matches = list(WORDS.finditer(physical))
        forms = [_forms(word[0].casefold()) for word in matches]
        scored = []
        for idx, word in enumerate(matches):
            for label, name in {entry for key in forms[idx] for entry in self.labels.get(key, ())}:
                end = idx + len(label)
                if end > len(matches) or not all(set(_forms(term)).intersection(lexemes) for term, lexemes in zip(label, forms[idx:end])):
                    continue
                a, b = word.start(), matches[end - 1].end()
                prefix = physical[max(0, a - 85):a]
                local_prefix = re.split(r'[;.!?]', prefix)[-1]
                if _CONTEXT_PLACE.search(local_prefix) or _REGION_DETAIL.search(local_prefix):
                    continue
                if _STRUCTURE.search(physical[:a]) and (_NAMED.search(local_prefix) or re.search(r'\s[—–-]\s*$',local_prefix)):
                    rank = 6
                elif _ARRIVE.search(local_prefix) or (
                    not physical[:a].strip() and _IN_PLACE.search(physical[b:b+70])
                ):
                    rank = 5
                elif _ORIGIN.search(local_prefix):
                    if not _DEPART.search(physical):
                        continue
                    rank = 5
                elif _PLACE_PREP.search(local_prefix):
                    rank = 4
                elif _IN_PLACE.search(physical[max(0,a-50):min(len(physical),b+60)]) and not _REGIONAL.search(name):
                    rank = 3
                else:
                    continue
                if _REGIONAL.search(name):
                    rank = min(rank, 1)
                if _LOCAL_LANDMARK.search(name):
                    rank = min(rank, 2)
                scored.append((rank, b - a, a, b, name))
        if not scored:
            if match := _BANK.search(physical):
                return match[0], {'start': offset + match.start(), 'end': offset + match.end(), 'quote':match[0]}
            if _GOING.search(physical) and (match := _PATH_AREA.search(physical)):
                a, b = match.span(1)
                return match[1], {'start': offset + a, 'end': offset + b, 'quote': match[1]}
            return None
        rank = max(item[0] for item in scored)
        best = [item for item in scored if item[0] == rank]
        if len({item[-1] for item in best}) > 1:
            return None
        _, _, a, b, name = max(best, key=lambda item: (item[1], -item[2]))
        return name, {'start': offset + a, 'end': offset + b, 'quote': physical[a:b]}

