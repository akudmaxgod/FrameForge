"""Conservative identity matching shared by storyboard and presence validation.

Roles and relationship words are context, never global identity aliases.
Unknown full names must not silently resolve through a known first name.
"""
import json
import re
from functools import lru_cache

VERSION = 'entity-identity/1'
WORD = re.compile(r"[^\W_]+(?:[-’'][^\W_]+)*", re.UNICODE)
GENERIC = {'отец','мать','сын','дочь','брат','сестра','муж','жена','король','королева',
           'лорд','командующий','лорд-командующий','доктор','врач','учитель','капитан',
           'главнокомандующий','правитель','принц','принцесса','десница','начальник',
           'мужчина','женщина','человек','герой','father','mother','son','daughter',
           'king','queen','doctor','captain','commander','teacher','lord','man','woman'}

@lru_cache(maxsize=16000)
def lemma(word):
    from .named_event_coverage import _morph
    morph = _morph()
    if not morph:return word.casefold()
    parsed=morph.parse(word.casefold())
    if 'Name' in parsed[0].tag and 'Fixd' in parsed[0].tag:
        regular=[p for p in parsed if 'Name' in p.tag and 'Fixd' not in p.tag]
        if regular:return regular[0].normal_form
    return parsed[0].normal_form

@lru_cache(maxsize=16000)
def words(text): return tuple(lemma(m.group()) for m in WORD.finditer(text or ''))

def specific_label(label):
    parts=words(label)
    return bool(parts) and not any(p in GENERIC for p in parts)

def labels(character):
    aliases=character.get('aliases') or []
    if isinstance(aliases,str): aliases=json.loads(aliases)
    primary=character.get('canonical_name') or character.get('name') or ''
    return list(dict.fromkeys(x for x in [primary,character.get('name'),*aliases]
                              if x and (x==primary or specific_label(x))))

def gender(character):
    explicit=str(character.get('gender') or character.get('sex') or '').casefold()
    if explicit in ('female','femn','женский','женщина'):return 'femn'
    if explicit in ('male','masc','мужской','мужчина'):return 'masc'
    # Explicit self-description takes precedence over grammatical guesses about names.
    description = str(character.get('description') or '').lstrip().casefold()
    if re.match(r'^(?:an?\s+)?(?:adult\s+|young\s+|elderly\s+)?(?:woman|female|girl)\b|^(?:молодая\s+|пожилая\s+)?(?:женщина|девушка|девочка|дочь|сестра|вдова)\b', description):
        return 'femn'
    if re.match(r'^(?:an?\s+)?(?:adult\s+|young\s+|elderly\s+)?(?:man|male|boy)\b|^(?:молодой\s+|пожилой\s+)?(?:мужчина|юноша|мальчик|сын|брат|вдовец)\b', description):
        return 'masc'
    descriptor = re.match(r'^[^,.!?;:]{1,48},\s+([а-яё]+)', description)
    if descriptor:
        from .named_event_coverage import _morph
        morph = _morph()
        if morph:
            tag = morph.parse(descriptor[1])[0].tag
            if tag.POS == 'PRTF' and tag.gender:
                return tag.gender
    first=WORD.search(character.get('canonical_name') or character.get('name') or '')
    if first:
        from .named_event_coverage import _morph
        morph=_morph()
        if morph:
            candidates=morph.parse(first.group())
            named=[p for p in candidates if p.is_known and 'Name' in p.tag and p.tag.gender]
            if named:return named[0].tag.gender
    return None

def _proper_neighbor(token):
    if not token or not token[0].isupper():return False
    from .named_event_coverage import _morph
    morph=_morph()
    if not morph:return True
    parses=morph.parse(token)
    return any(('Surn' in p.tag or 'Patr' in p.tag) for p in parses) or parses[0].tag.POS is None

@lru_cache(maxsize=2048)
def _name_forms(label):
    """Case forms of a proper name by its ending. The dictionary takes a rare name for an
    adjective or a verb and loses the heroine in "he saw Arya" while it finds her elsewhere."""
    if not re.fullmatch(r'[А-ЯЁ][а-яё]{2,}', label):
        return ()
    name = label.casefold()
    if name[-1] in 'бвгджзклмнпрстфхцчшщ':
        endings, stem = ('а', 'у', 'ом', 'е'), name
    elif name[-1] == 'а':
        endings, stem = ('и' if name[-2] in 'гкхжшчщ' else 'ы', 'е', 'у', 'ой', 'ою', 'ей'), name[:-1]
    elif name[-1] == 'я':
        endings, stem = ('и', 'е', 'ю', 'ей', 'ею', 'ёй'), name[:-1]
    else:
        return ()
    return tuple(stem + ending for ending in endings)


@lru_cache(maxsize=2048)
def _ambiguous_adjective(label):
    from .named_event_coverage import _morph
    morph=_morph()
    if not morph or not label[:1].isupper() or not WORD.fullmatch(label):
        return None
    tag=morph.parse(label)[0].tag
    return tag if tag.POS=='ADJF' and 'Apro' in tag else None


def mentions(text, characters, diagnostics=None):
    """Return non-overlapping longest, unambiguous identity spans."""
    spans=list(WORD.finditer(text));normalized=tuple(lemma(m.group()) for m in spans)
    # A form that is another person's own name belongs to that person: Alexander's is also Alexandra.
    known={word for c in characters for label in labels(c) for word in words(label)}
    def same(position,word,original):
        token=spans[position].group()
        return normalized[position]==word or (token[0].isupper() and normalized[position] not in known
                                              and token.casefold() in _name_forms(original))
    matches=[]
    for index,c in enumerate(characters):
        for label in labels(c):
            key=words(label);parts=[m.group() for m in WORD.finditer(label)]
            for start in range(len(spans)-len(key)+1):
                end=start+len(key)
                if not all(same(start+i,key[i],parts[i]) for i in range(len(key))):
                    continue
                adjective=_ambiguous_adjective(label)
                if adjective is not None:
                    # A noun-like name can otherwise match ordinary inflections
                    # of an adjectival pronoun. Require proper spelling and
                    # reject the adjective when it qualifies the following noun.
                    from .named_event_coverage import _morph
                    morph=_morph()
                    token=spans[start].group()
                    if not token[0].isupper():
                        continue
                    tag=morph.parse(token)[0].tag
                    if adjective.number!=tag.number:
                        continue
                    if end<len(spans) and not text[spans[end-1].end():spans[end].start()].strip():
                        if any(t.tag.POS=='NOUN' and t.tag.number==tag.number and t.tag.case==tag.case
                               for t in morph.parse(spans[end].group())):
                            continue
                # A short name inside a different/unknown explicit full name is unsafe.
                if len(key)==1:
                    neighbors=[k for k in (start-1,end) if 0<=k<len(spans) and _proper_neighbor(spans[k].group())
                               and not re.search(r'[.!?;,\n]',text[min(spans[k].end(),spans[start].end()):max(spans[k].start(),spans[start].start())])]
                    if neighbors and not any(len(words(full))>1 and
                        any(a+len(words(full))<=len(spans) and a<=start<a+len(words(full)) and
                            all(same(a+i,w,p.group()) for i,(w,p) in enumerate(zip(words(full),WORD.finditer(full))))
                            for a in range(max(0,start-len(words(full))+1),start+1))
                        for full in labels(c)):
                        if diagnostics is not None:
                            lo=min([start,*neighbors]);hi=max([end,*[n+1 for n in neighbors]])
                            diagnostics.append({'code':'short_alias_conflicts_with_full_name','start':spans[lo].start(),'end':spans[hi-1].end(),'quote':text[spans[lo].start():spans[hi-1].end()],'candidate':c.get('canonical_name') or c.get('name')})
                        continue
                matches.append((len(key),start,end,index))
    selected=[];occupied=set()
    for length,start,end,index in sorted(matches,key=lambda x:(-x[0],x[1],x[3])):
        owners={m[3] for m in matches if m[:3]==(length,start,end)}
        if len(owners)!=1:
            if diagnostics is not None:diagnostics.append({'code':'ambiguous_name','start':spans[start].start(),'end':spans[end-1].end(),'quote':text[spans[start].start():spans[end-1].end()]})
            occupied.update(range(start,end));continue
        if occupied.intersection(range(start,end)):continue
        selected.append((index,spans[start].start(),spans[end-1].end()))
        occupied.update(range(start,end))
    return sorted(selected,key=lambda item:item[1])

_REPORTED_CONTENT = re.compile(
    r'\b(?:узна(?:л[аи]?|ли|ёт|ют|в)|выясни\w*|услыша\w*|поня(?:л[аи]?|ли|в)|'
    r'сообщ\w*|рассказ\w*|сказа\w*|говор\w*|предупреди\w*|'
    r'прочита\w*|долож\w*|написа\w*|известно)'
    r'(?:\s+[\w-]+){0,5}(?P<ru>,\s*что\s+)'
    r'|\b(?:learn\w*|heard|hear\w*|report\w*|said|says?|told|tell\w*|'
    r'inform\w*|discover\w*|warn\w*|wrote|writ\w*)'
    r'(?:\s+[\w-]+){0,5}(?P<en>\s+that\s+)',
    re.I,
)


@lru_cache(maxsize=2048)
def reported_content(text):
    spans = []
    cursor = 0
    for match in _REPORTED_CONTENT.finditer(text):
        if match.start() < cursor:
            continue
        stop = re.search(r'[.!?;\n]', text[match.end():])
        cursor = match.end() + stop.start() if stop else len(text)
        spans.append((match.start('ru' if match['ru'] else 'en'), match.end(), cursor, bool(match['ru'])))
    return tuple(spans)


def visual_reporting_action(text):
    # Retain the act of reporting and omit the scene described in the report.
    for start, _, stop, russian in reversed(reported_content(text)):
        text = text[:start] + (' новость' if russian else ' the news') + text[stop:]
    return text


def presence_kind(text,start,end):
    """Explicit grammatical mention cues; a death/action itself is not excluded."""
    if any(begin <= start < stop for _, begin, stop, _ in reported_content(text)):
        return 'mentioned'
    prefix=text[max(0,start-100):start].casefold()
    if re.search(r'\b(?:(?:зна\w*|изуч\w*|чита\w*)\s+истори\w*|'
                 r'не\s+(?:увид\w*|встрет\w*|встреч\w*|застан\w*)(?:\s+\w+){0,2}|'
                 r'численност\w*|армия|войск\w*)\s+$', prefix):
        return 'mentioned'
    if re.search(r'\b(?:спрос\w*|спрашива\w*)[^.?!;]{0,45},\s*(?:когда|где|почему|зачем|как)\s+(?:\w+\s+){0,3}$', prefix):
        return 'mentioned'
    if re.search(r'(?:портрет\w*|стату\w*|бюст\w*|изображени\w*|portrait of|statue of)\s+(?:\w+\s+){0,3}$',prefix):return 'depicted'
    if re.search(r'(?:по словам|как писал\w*|как отмечал\w*|автор\w*|according to|as written by)\s+(?:\w+\s+){0,2}$',prefix):return 'mentioned'
    if re.search(r'(?:письм\w*\s+(?:от\s+)?|сообщени\w*\s+от\s+|letter from\s+|message from\s+)$',prefix):
        from .named_event_coverage import _morph
        morph=_morph();first=WORD.search(text[start:end])
        if morph and first and not prefix.endswith('от ') and any('datv' in p.tag for p in morph.parse(first.group())):return 'physical'
        return 'mentioned'
    if re.search(r'(?:вспомина\w*|вспомни\w*|обсужда\w*|помни\w*|дума\w*\s+о|рассказ\w*\s+о|говор\w*\s+о|remember\w*|discuss\w*|about)\s+(?:\w+\s+){0,2}$',prefix):return 'mentioned'
    if re.search(r'(?:после\s+смерти|смерти|гибели|происхождении|родств\w*\s+с|сыном|дочерью|отцом|матерью)\s+(?:\w+\s+){0,2}$',prefix):return 'mentioned'
    # Possessive/genitive relatives are not the acting owner of a short-name alias.
    if re.search(r'(?:отец|мать|сын|дочь|жена|муж|брат|сестра)\s+$',prefix):return 'mentioned'
    if re.search(r'\b(?:если бы|if)\b[^.!?]*$',prefix):return 'mentioned'
    return 'physical'
