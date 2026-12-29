"""Source-bound text frames after the two-pass global entity/event analysis.

The registry/cache describe the story, not a requested editing density. This
projection is deliberately local, repeatable for different targets, and makes
no provider calls. It does not certify the visual interpretation of narration.
"""
import bisect
import copy
import hashlib
import heapq
import json
import re
from functools import lru_cache

from razdel import sentenize

VERSION='text-storyboard/8'
WORDS=re.compile(r"[^\W_]+(?:[-’'][^\W_]+)*",re.UNICODE)

@lru_cache(maxsize=16000)
def lemma(word):
    from ..named_event_coverage import _morph
    morph=_morph()
    return morph.parse(word)[0].normal_form if morph else word.casefold()

def tokens(text):
    return tuple(lemma(m.group().casefold()) for m in WORDS.finditer(text))

def _labels(characters):
    from ..entity_identity import labels as identity_labels
    class LabelIndex(dict):pass
    result={}
    for index,c in enumerate(characters):
        for label in identity_labels(c):
            key=tokens(label or '')
            if key:result.setdefault(key,set()).add(index)
    labels=LabelIndex({k:next(iter(v)) for k,v in result.items() if len(v)==1});labels.characters=characters
    return labels

def _mentions(text,labels):
    if hasattr(labels,'characters'):
        from ..entity_identity import mentions
        return list(dict.fromkeys(index for index,_,_ in mentions(text,labels.characters)))
    words=tokens(text);found={}
    for label,index in labels.items():
        for at in range(len(words)-len(label)+1):
            if words[at:at+len(label)]==label:
                found.setdefault(index,at)
                break
    return sorted(found,key=lambda i:found[i])

def _cuts(story,target):
    words=list(WORDS.finditer(story))
    if not words:raise ValueError('Для раскадровки нужен текст с содержательными словами.')
    # Never manufacture empty/repeated frames to satisfy an impossible budget.
    count=min(target,len(words))
    starts=[m.start() for m in words]
    candidates={m.start():1 for m in words[1:]}
    sentences=list(sentenize(story))
    for s in sentences[1:]:candidates[s.start]=4
    for m in re.finditer(r'[,;:—–](?:[»”\"])?\s+(?=\S)',story):
        at=m.end()
        if at in candidates:candidates[at]=3
    paragraphs=[m.end() for m in re.finditer(r'\n\s*\n\s*(?=\S)',story)]
    for at in paragraphs:
        if at in candidates:candidates[at]=5
    boundaries=[0,*paragraphs,len(story)] if len(paragraphs)+1<=count else [0,len(story)]
    boundaries=sorted(set(boundaries))
    pool=sorted(candidates)
    def best(a,b):
        ai,bi=bisect.bisect_left(starts,a),bisect.bisect_left(starts,b)
        total=bi-ai
        if total<2:return None
        ranked=[]
        for cut in pool[bisect.bisect_right(pool,a):bisect.bisect_left(pool,b)]:
            left=bisect.bisect_left(starts,cut)-ai;right=total-left
            if min(left,right)<1:continue
            # Prefer punctuation, while avoiding a pathological one-word tail
            # when a more balanced source boundary is available.
            rank=2*left*right*(1+.16*(candidates[cut]-1))
            ranked.append((rank,-abs(left-right),-cut,cut))
        if not ranked:return None
        rank,_,_,cut=max(ranked)
        return (-rank,a,b,cut)
    heap=[]
    for a,b in zip(boundaries,boundaries[1:]):
        item=best(a,b)
        if item:heapq.heappush(heap,item)
    while len(boundaries)-1<count and heap:
        _,a,b,cut=heapq.heappop(heap)
        bisect.insort(boundaries,cut)
        for left,right in [(a,cut),(cut,b)]:
            item=best(left,right)
            if item:heapq.heappush(heap,item)
    spans=[]
    for a,b in zip(boundaries,boundaries[1:]):
        while a<b and story[a].isspace():a+=1
        while b>a and story[b-1].isspace():b-=1
        spans.append((a,b))
    return spans,sentences

_SUBJECT_PRONOUN = re.compile(r'\b(он|она|he|she)\b', re.I)
_POSSESSIVE_AGENCY = re.compile(
    r'^\s*(?:(?:но|а|и|затем|потом|but|then)\s+)?(е[ёе]|его|her|his)\s+'
    r'(?:конфликт|выбор|решени[ея]|поступок|попытка|отказ|возвращение|переезд|реакция|'
    r'conflict|choice|decision|attempt|refusal|return|reaction)\b', re.I)
_DATIVE_RECIPIENT = re.compile(
    r'^\s*(?:(?:но|а|и|затем|потом)\s+)?(ей|ему)\s+(?:\w+\s+){0,2}'
    r'(?:говор\w*|сказ\w*|сообщ\w*|предлож\w*|объясн\w*|ответ\w*|'
    r'вруч\w*|да[юеё]\w*|дар\w*|переда\w*)\b', re.I)
_PERSONAL_GENDERS = {'он':'masc', 'he':'masc', 'его':'masc', 'his':'masc', 'ему':'masc'}
_CONTEXTUAL_ROLES = {
    'ученица':'femn', 'ученик':'masc', 'студентка':'femn', 'студент':'masc',
    'зрительница':'femn', 'зритель':'masc', 'наблюдательница':'femn', 'наблюдатель':'masc',
    'девушка':'femn', 'юноша':'masc', 'королева':'femn', 'король':'masc',
    'исследовательница':'femn', 'исследователь':'masc',
}
_NEW_SUBJECT = re.compile(
    r'\b(?:друг\w*|нов\w*|незнаком\w*|неки[йея]|люб\w*|какой-то|какая-то|'
    r'another|new|some|a different|an unfamiliar)\s+(?:\w+\s+){0,2}$', re.I)


_TOWARDS = re.compile(
    r'(?<!\w)(?:к|ко|о|об|обо|про|для|ради|без|до|против|из-за|насч[её]т|вместо|'
    r'to|towards?|about|for|without|against|instead of|because of)\s+(?:\w+\s+)?$', re.I)


def _talked_about(sentences, context, characters, episodes):
    """"A long way to Anna" does not seat her on the ship.

    A name after such a preposition is a goal or a topic. Move it out of the
    frame when the analyzer, which read the whole scene, did not put the person
    there either; if it did, the person may well stand next to the hero.
    """
    from ..entity_identity import mentions
    result = []
    for sentence, (physical, mentioned, depicted) in zip(sentences, context):
        scene = next((e for e in episodes if (e.get('source_start') or 0) <= sentence.start < (e.get('source_end') or 0)), None)
        present = set((scene or {}).get('characters') or [])
        away = []
        if present and any(characters[i]['name'] not in present for i in physical):
            spots = {}
            for i, a, _ in mentions(sentence.text, characters, []):
                spots.setdefault(i, []).append(a)
            away = [i for i in physical if characters[i]['name'] not in present and spots.get(i)
                    and all(_TOWARDS.search(sentence.text[:a]) for a in spots[i])]
        result.append(([i for i in physical if i not in away], [*mentioned, *(i for i in away if i not in mentioned)], depicted))
    return result


def _role_gender(text):
    # A local role can name a participant only when the sentence explicitly
    # links back, continues a comparison, or repeats the point of view.
    from ..named_event_coverage import _morph
    morph=_morph()
    if not morph:
        return None
    for word in WORDS.finditer(text):
        gender=_CONTEXTUAL_ROLES.get(lemma(word.group().casefold()))
        if not gender:
            continue
        prefix=text[:word.start()]
        if _NEW_SUBJECT.search(prefix) or not any(
            re.search(pattern, prefix, re.I) for pattern in (
                r'\b(?:так(?:ой|ая|ое|ого|ую|им)|эт(?:от|а|о|ого|ой|у)|тот же|та же|the same)\b',
                r'^\s*у\s+$', r'\b(?:дело|суть|проблема|трудность|особенность)\s+в\s+том,\s*что\s+$',
            )
        ):
            continue
        case='gent' if re.fullmatch(r'\s*у\s+',prefix,re.I) else 'nomn'
        if any('NOUN' in p.tag and 'anim' in p.tag and 'sing' in p.tag and case in p.tag
               for p in morph.parse(word.group())):
            return gender
    return None


def sentence_cast(sentences,characters):
    """Resolve named participants and unambiguous local continuations."""
    from ..entity_identity import gender as character_gender, mentions, presence_kind, reported_content

    from .visual_context import is_context_person, period, visual_status

    genders=[character_gender(c) for c in characters]
    context=[];issues=[];last_actors=[];last_reported=[];recent_actors=[];recent_mentions=[]
    for sentence in sentences:
        text=sentence.text
        status=visual_status(text)
        time=period(text,sentence.start) if status=='event' else None
        if time and time['layer'] in ('modern','research'):
            last_actors=[];last_reported=[];recent_actors=[];recent_mentions=[]
        diagnostics=[]
        names=mentions(text,characters,diagnostics)
        for issue in diagnostics:
            if any(a<=issue['start'] and b>=issue['end'] for _,a,b in names):
                continue
            issue.update(start=issue['start']+sentence.start,end=issue['end']+sentence.start)
            if issue not in issues:
                issues.append(issue)

        physical=[];mentioned=[];depicted=[]
        for index in dict.fromkeys(i for i,_,_ in names):
            kinds={'mentioned' if is_context_person(text,a) else presence_kind(text,a,b)
                   for i,a,b in names if i==index}
            if 'physical' in kinds:
                physical.append(index)
            elif 'depicted' in kinds:
                depicted.append(index)
            else:
                mentioned.append(index)

        pronoun=next((m for m in _SUBJECT_PRONOUN.finditer(text)
            if presence_kind(text,*m.span(1))=='physical' and not is_context_person(text,m.start())
            and not re.search(r'\bесли\b|[«“]',text[:m.start()],re.I)
            and not _NEW_SUBJECT.search(text[:m.start()])),None)
        personal=pronoun or _POSSESSIVE_AGENCY.match(text) or _DATIVE_RECIPIENT.match(text)
        wanted = _PERSONAL_GENDERS.get(personal[1].casefold(),'femn') if personal else _role_gender(text)
        if wanted and not any(genders[i] in (wanted,None) for i in physical):
            candidates=[]
            for prior in ([last_actors] if personal else [last_actors,*reversed(recent_actors)]):
                candidates=[i for i in prior if genders[i]==wanted or (len(prior)==1 and genders[i] is None)]
                if candidates:
                    break
            if not candidates and pronoun:
                candidates=[i for i in last_reported if genders[i]==wanted]
            if not candidates and not personal and re.match(r'^\s*у\s+',text,re.I):
                for prior in reversed(recent_mentions):
                    candidates=[i for i in prior if genders[i]==wanted]
                    if candidates:
                        break
            if len(candidates)==1 and candidates[0] not in mentioned:
                physical.insert(0,candidates[0])
        recent_actors=[*recent_actors[-1:],last_actors]
        recent_mentions=[*recent_mentions[-1:],mentioned]
        last_actors=physical
        last_reported=list(dict.fromkeys(i for i,a,_ in names if i in mentioned
            and any(begin<=a<stop for _,begin,stop,_ in reported_content(text))))
        context.append((physical,mentioned,depicted))
    return context,issues


_SCENE_BREAK=re.compile(r'(?m)^[ \t]*(?:[-*_=~][ \t]*){3,}$|^[ \t]*#{1,6}[ \t]')
_PLACEHOLDER_PLACE='Обстановка по исходному фрагменту'

def _scene_place(episode,start,stop):
    """Place of the analyzer's scene that overlaps this frame, if it names one."""
    if not episode or min(stop,episode.get('source_end',0))<=max(start,episode.get('source_start',0)):
        return ''
    value=episode.get('location_ref') or episode.get('location') or ''
    value=value.strip() if isinstance(value,str) else ''
    return '' if value==_PLACEHOLDER_PLACE else value

def plan(analysis,story,target,*,flow_composition=None):
    if target is None:return analysis
    from ..domain import MAX_SCENES
    if type(target) is not int or not 1<=target<=MAX_SCENES:
        raise ValueError('Некорректное выбранное количество кадров.')
    source_hash=hashlib.sha256(story.encode()).hexdigest()
    previous=(analysis.get('diagnostics') or {}).get('storyboard') or {}
    layered = flow_composition == 'foreground'
    if (previous.get('version')==VERSION and previous.get('requested_frames')==target
            and previous.get('story_sha256')==source_hash
            and bool(previous.get('layered_composition')) == layered
            and len(analysis.get('scenes',[]))==previous.get('actual_frames')):
        from ..source_contract import require_complete_coverage
        require_complete_coverage(story,analysis['scenes'])
        return analysis
    result=copy.deepcopy(analysis)
    # A second density request must not treat already generated frames as new
    # semantic episodes. Retain the original lightweight event description.
    episodes=copy.deepcopy(previous.get('semantic_episodes') or result.get('scenes') or [])
    spans,_=_cuts(story,target)
    from .visual_context import PlaceIndex, period, visual_status, visual_text, visual_units
    sentences=list(visual_units(story))
    from ..subject_policy import enrich, normalize_scene
    characters=enrich(result.get('characters',[]), result.get('cast_bible'))
    sentence_starts=[s.start for s in sentences]
    from ..entity_identity import reported_content
    sentence_context,identity_issues=sentence_cast(sentences,characters)
    sentence_context=_talked_about(sentences,sentence_context,characters,episodes)
    index=PlaceIndex(result.get('locations',[]))
    ids_by_location={item['name']:item.get('id','') for item in result.get('locations',[])}
    cues=[]
    current_place=current_period=None
    place_crossed=False
    previous_stop=0
    previous_text=''
    for unit in sentences:
        status=visual_status(unit.text)
        gap=story[previous_stop:unit.start]
        # The sentence splitter may glue a separator line to the start of the next sentence.
        if _SCENE_BREAK.search(gap+unit.text[:80]):
            # An explicit scene separator ends the place and the period.
            current_place=current_period=None
            place_crossed=False
            previous_text=''
        elif re.search(r'\n\s*\n',gap):
            # An ordinary paragraph break keeps the place: the scene usually continues and
            # the text heuristic does not recognise every phrasing. The period and sentence
            # context are reset as before; the carried place is marked as crossing a break
            # so the analyzer's scene location can override it.
            current_period=None
            previous_text=''
            place_crossed=current_place is not None
        time=period(visual_text(unit.text,status),unit.start) if status!='hypothetical' else None
        if time:
            if current_period and current_period['layer']!=time['layer']:
                current_place=None
                place_crossed=False
            current_period=time
        place=index.find(unit.text,unit.start,status,previous_text)
        previous_text=unit.text
        if place:
            current_place=place
            place_crossed=False
        source='explicit' if place else 'none' if not current_place else 'carried_paragraph' if place_crossed else 'carried'
        cues.append((status,current_place,current_period,source))
        previous_stop=unit.stop
    shots = ('wide shot', 'medium shot', 'medium close-up' if layered else 'close-up')
    frames=[]
    for number,(a,b) in enumerate(spans,1):
        si=max(0,bisect.bisect_right(sentence_starts,a)-1)
        selected=[i for i in range(si,bisect.bisect_left(sentence_starts,b)) if sentences[i].stop>a]
        physical=list(dict.fromkeys(i for n in selected for i in sentence_context[n][0]))
        mentioned=list(dict.fromkeys(i for n in selected for i in sentence_context[n][1]))
        depicted=list(dict.fromkeys(i for n in selected for i in sentence_context[n][2]))
        quote=story[a:b]
        lead=max(selected,key=lambda n:min(b,sentences[n].stop)-max(a,sentences[n].start),default=si)
        complete_a=min([a,*[sentences[i].start for i in selected]])
        complete_b=max([b,*[sentences[i].stop for i in selected]])
        # Select original episode only for provenance, never copy its summary,
        # participant list, medical state, location or guessed era into a frame.
        parent=max(enumerate(episodes),key=lambda pair:max(0,min(b,pair[1].get('source_end',0))-max(a,pair[1].get('source_start',0))),default=(-1,{}))
        names=[characters[i]['name'] for i in physical]
        cids=[characters[i].get('cast_id') or characters[i].get('id') or characters[i]['name'] for i in physical]
        has_report = any(cues[n][0]=='reported' for n in selected)
        beat = quote
        if has_report:
            pieces = []
            for n in selected:
                sentence = sentences[n]
                excerpt = story[max(a, sentence.start):min(b, sentence.stop)]
                spans = reported_content(sentence.text)
                if any(sentence.start + begin < b and sentence.start + stop > a
                       for _, begin, stop, _ in spans) or (cues[n][0]=='reported' and not spans):
                    excerpt = visual_text(sentence.text,cues[n][0])
                pieces.append(excerpt)
            beat = ' '.join(pieces).strip()
        status, place, time, place_source = cues[lead]
        loc=place[0] if place else ''
        scene_place=_scene_place(parent[1],a,b)
        if place_source=='carried_paragraph':
            # A place inherited across a paragraph break is only a guess; the analyzer saw the
            # whole scene and splits scenes on a change of place, so its location wins.
            if scene_place:
                loc,place_source=scene_place,'scene'
            else:
                place_source='carried'
        elif place_source=='none':
            if scene_place:
                loc,place_source=scene_place,'scene'
            else:
                place_source='unresolved'
        lid=ids_by_location.get(loc,'')
        frame={
            'beat':beat,'heading':'','source_start':a,'source_end':b,'source_quote':quote,
            'source_alignment':'exact_text_frame','analysis_authority':'deepseek-v2',
            'characters':names,'character_ids':cids,'visible_people':len(names),'raw_visible_people':len(names),
            'population_count_basis':'named_identity_registry',
            'population_policy':'scene_participants' if names else 'source_unspecified','episodic_people':[],
            'mentioned_characters':[characters[i]['name'] for i in mentioned],
            'depicted_people':[characters[i]['name'] for i in depicted],
            'offscreen_characters':[],'voice_only_characters':[],
            'location':loc or 'Обстановка по исходному фрагменту','location_ref':loc if lid else '','location_id':lid,'time':time['name'] if time else '',
            'shot':shots[(number-1)%len(shots)],
            'emotion':'','wardrobe':{n:'default' for n in names},'props':[],'negative':'',
            'continuity_before':'','continuity_after':'',
            'duration_sec':round(max(1,len(re.sub(r'\s+',' ',quote))/15),3),
            'storyboard_frame':{'version':VERSION,'position':number,'semantic_episode':parent[0]+1,
                'sentence_source':{'start':complete_a,'end':complete_b,'quote':story[complete_a:complete_b]},
                'reported_content': has_report,
                'visual_source_context': {'status':status, 'place':place, 'period':time, 'place_source':place_source},
                'interpretation_status':'source_bound_draft','location_unresolved':not bool(loc),'semantic_accuracy_measured':False},
        }
        frames.append(normalize_scene(frame, characters))
    result['scenes']=frames
    info={'version':VERSION,'requested_frames':target,'actual_frames':len(frames),
          'identity_resolution_issues':identity_issues,
          'semantic_episodes_count':len(episodes),'semantic_episodes':episodes,
          'story_sha256':source_hash,'method':'local_source_partition_after_global_analysis',
          'source_coverage_complete':True,'semantic_accuracy_measured':False,'additional_model_requests':0}
    if layered:
        info['layered_composition'] = True
    result.setdefault('diagnostics',{}).update(storyboard=info,scenes_count=len(frames))
    result.setdefault('warnings',[]).append('Кадры разделены по точным фрагментам сценария; локальная раскадровка не подтверждает смысловую точность изображения.')
    if len(frames)!=target:
        result['warnings'].append(f'Выбрано {target} кадров; текст допускает {len(frames)} непустых фрагментов. Повторяющиеся пустые кадры не добавлялись.')
    result['diagnostics']['warnings']=list(result['warnings'])
    result['diagnostics']['unresolved_warnings_count']=len(result['warnings'])
    from ..source_contract import require_complete_coverage
    require_complete_coverage(story,frames)
    return result
