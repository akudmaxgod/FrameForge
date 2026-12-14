"""Bind documentary illustrations to the source and isolate incompatible reuse."""
from collections import defaultdict
import hashlib
import re

VERSION = 1

_CARRIER_CUE = re.compile(
    r'\b(?:подлод\w*|лодк\w*|корабл\w*|крейсер\w*|ракетонос\w*|рубк\w*|палуб\w*|'
    r'корпус\w*|цистерн\w*|отсек\w*|экипаж\w*|всплы\w*|погружа\w*|водоизмещени\w*|'
    r'шахт\w*|торпедн\w*|на борту|подводн\w+ город)\b', re.I)
_MENTION_ONLY = re.compile(r'\b(?:напомина\w*|как отдельн\w*|вдвое меньше|превзош\w*|на смену)\b',re.I)
_R39 = re.compile(r'\b[рp][ -]39\b', re.I)
_ARCHANGELSK = re.compile(r'\bархангельск\b', re.I)
_BAD_CARRIER = re.compile(
    r'\b(?:обычн\w+ корабл\w*|надводн\w+ (?:корабл\w*|судн\w*)|морск\w+ корабл\w*|'
    r'военн\w+ корабл\w*|поверхностн\w+ корабл\w*|surface (?:warship|ship)|наземн\w*|'
    r'сухопутн\w*|на стапеле|ракета с (?:шестью )?торпедн\w*)\b', re.I)


def prepare_frames(frames, story):
    """Exact quotation evidence; neighbouring quotes can resolve references only."""
    for index, frame in enumerate(frames):
        frame['context_before'] = ' '.join(story[max(0,frame['source_start']-330):frame['source_start']].split())
        frame['context_after'] = ' '.join(story[frame['source_end']:frame['source_end']+250].split())
    anchors = naval_anchors(frames, story)
    for frame, anchor in zip(frames, anchors):
        if anchor:
            frame['subject_anchor'], frame['subject_evidence'] = anchor


def naval_anchors(frames, story):
    """Recognize the existing naval project vocabulary without promoting comparisons."""
    from .material_search.scenario_visual import (
        project_profile, _vessels, TYPHOON, DONSKOY, BOREI, BELGOROD, OHIO,
    )

    if project_profile({'story':story}) != 'typhoon_history':
        return [None] * len(frames)
    names = {
        TYPHOON:'подводная лодка проекта 941 «Акула»',
        DONSKOY:'подводная лодка ТК-208 «Дмитрий Донской»',
        BOREI:'подводная лодка проекта 955 «Борей»',
        BELGOROD:'подводная лодка «Белгород»',
        OHIO:'подводная лодка типа «Огайо»',
    }
    explicit = [_vessels(frame['narration']) for frame in frames]
    first_main = next(((index, frame['narration']) for index,frame in enumerate(frames)
                       if explicit[index] == [TYPHOON]), (None,''))
    current, evidence = '', ''
    result = []
    for index, frame in enumerate(frames):
        quote = frame['narration']
        named = explicit[index]
        # An explicit newly introduced vessel may be mentioned alongside an older one.
        if BELGOROD in named and re.search(r'флот получил|появился',quote,re.I):
            named = [BELGOROD]
        if _ARCHANGELSK.search(quote) and re.search(r'\bлодк|авари',quote,re.I):
            current,evidence = 'подводная лодка проекта 941 «Архангельск»',quote
        elif len(named)==1 and (not _MENTION_ONLY.search(quote)
                                or (_MENTION_ONLY.search(quote) and re.search(r'на смену пришли|Поэтому «Акула»',quote,re.I))):
            current,evidence = names[named[0]],quote
        elif _R39.search(quote):
            current,evidence = names[TYPHOON],quote
        owner, owner_quote = current,evidence
        if not current and first_main[0] is not None and 0<first_main[0]-index<=2:
            owner,owner_quote = names[TYPHOON],first_main[1]
        # A retrospective comparison can depict the old vessel without resetting
        # who the following sentence (about the successor generation) describes.
        if re.search(r'ради двадцати\b.*\bширок\w+ корабл',quote,re.I|re.S):
            owner,owner_quote = names[TYPHOON],quote
        if re.search(r'американск\w+ и британск\w+ многоцелев\w+ лодки|\bобычн\w+ подводн\w+ лодк',quote,re.I):
            result.append(None)
        elif re.search(r'\bв (?:нос\w+|корм\w+)\b',quote,re.I) and owner:
            result.append((owner,owner_quote))
        elif (owner and _CARRIER_CUE.search(quote)
                and not re.search(r'они требовались на случай встречи|\bни одного корабля\b',quote,re.I)):
            result.append((owner,owner_quote))
        else:
            result.append(None)
    return result


def asset_bindings(frames, shots, catalog):
    """Produce one asset per distinct scene use; keep the shared identity intact."""
    purposes = defaultdict(set)
    for shot in shots:
        for key in [*shot.asset_keys, shot.support_asset_key]:
            if key:
                purposes[key].add((shot.focus, shot.function))
    previous = {}
    bindings = {}
    used = {}
    for frame, shot in zip(frames, shots):
        def bind(key, role):
            asset = catalog[key]
            quote = frame['narration']
            owner = frame.get('subject_anchor','')
            signature = (key, role, quote, shot.focus, owner)
            if signature in previous:
                return previous[signature]
            new_key = key if key not in used else 'doc_' + hashlib.sha256(repr(signature).encode()).hexdigest()[:24]
            previous[signature] = new_key
            update = {'key':new_key}
            if len(purposes[key]) > 1 and shot.layout != 'comparison':
                update.update(subject='Сюжетный объект в действии, описанном в текущей реплике.',
                              view='Самостоятельная композиция текущей сцены',
                              state='Состояние из текущей реплики')
            used[new_key] = asset.model_copy(update=update)
            bindings[new_key] = (frame, shot, role)
            return new_key

        shot.asset_keys = [bind(key,'основной план') for key in shot.asset_keys]
        if shot.support_asset_key:
            shot.support_asset_key = bind(shot.support_asset_key,'поясняющая деталь')
    return used, bindings


def staging(asset, frame, shot):
    quote = frame['narration']
    owner = frame.get('subject_anchor','')
    subject, view, state = asset.subject, asset.view, asset.state
    if owner and shot.layout != 'comparison':
        from .material_search.scenario_visual import _vessels

        named_owner = set(_vessels(owner))
        depicted = set(_vessels(' '.join((asset.identity,subject,state))))
        wrong_vessel = bool(named_owner and depicted - named_owner)
        if re.search(r'крышк\w* шахт|открыва\w+ люк',quote,re.I):
            subject = f'Крупный план крышки шахты на корпусе: {owner}. Край корпуса и рубка читаются в той же композиции.'
            view = 'крупный план с частью корпуса'
            state = 'Крышка открыта. Документальная иллюстрация эпизода.'
        elif re.search(r'торпедн\w+ аппарат',quote,re.I):
            subject = f'Носовая часть подводной лодки: {owner}. Торпедные аппараты показаны как часть лодки.'
            view = 'крупный план носовой части'
            state = 'Поясняющий вид носовой части.'
        elif wrong_vessel or _BAD_CARRIER.search(' '.join((subject,state))):
            subject = f'{owner.capitalize()} в ситуации из текущей реплики.'
            state = 'Состояние и обстановка соответствуют текущей реплике.'
    return subject,view,state


def describe(asset, frame, shot, role):
    quote = frame['narration']
    owner = frame.get('subject_anchor','')
    subject,view,state = staging(asset,frame,shot)
    identity = asset.identity
    if owner and shot.layout != 'comparison':
        identity = identity if owner.casefold() in identity.casefold() else owner
    lines = [
        f'Object identity: {identity}. {subject} View: {view}. State: {state}.',
        f'Роль изображения: {role}. Дословная текущая реплика, текст не рисовать: {quote[:850]}',
    ]
    if owner and shot.layout != 'comparison':
        lines.append(f'Связь с сюжетом: {owner}. Деталь должна читаться как часть этого объекта. '
                     'Не заменяй подлодку надводным судном, наземным объектом или сооружением.')
    elif re.search(r'\b(?:он[аио]?|е[её]|его|нег[оа]|не[йё]|них|ним|их|эт\w+|так\w+|здесь|там|тот же|той же)\b',quote,re.I):
        lines.append('Соседние реплики только для уточнения ссылок; их события не переносить в этот кадр: '
                     + ' | '.join(frame[k] for k in ('context_before','context_after') if frame.get(k)))
    lines.append('Визуализируй действие текущей реплики. Сравнения, отрицания, прозвища и планы не показывай как произошедшее событие. '
                 'Если в центре деталь, покажи узнаваемый фрагмент её носителя или окружения.')
    return ' '.join(lines)
