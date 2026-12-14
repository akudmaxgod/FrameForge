"""Editorial treatment for documentary explanations using the scientific storyboard."""
import re

OVERLAY_VERSION = 3

STYLE = ('Photoreal documentary reconstruction, widescreen editorial photography, natural material '
         'colours, practical lighting, clearly readable silhouettes, restrained warm amber accents. '
         'Respect the specified era, object identity, proportions and state. No baked-in text, '
         'numbers, arrows, labels, watermarks or graphic overlays.')

BRIEF = (
    'Документальное объяснение. Выбери постановку по смыслу текущей реплики. Масштаб и контекст — '
    'общий план с узнаваемым ориентиром; расположение частей в пространстве — физический настольный '
    'макет; скрытое устройство — разрез с частью внешней оболочки; работа отдельного узла — крупная '
    'деталь. Направление потока или силы показывай локальной геометрией только при основании в тексте. '
    'Для обычного события покажи само событие. Укажи выбранный приём и проекцию в asset.view, '
    'конкретную видимую постановку в subject. Для другого ракурса создай отдельный ключ, сохрани '
    'дословную identity с постоянными опознавательными признаками. Макет и разрез отмечай как '
    'реконструкцию. Числа и короткие подписи накладываются локально, оставь нижний левый угол '
    'свободным. Не рисуй инфографику в иллюстрации. Не добавляй детали, которых нельзя обосновать. '
    'Покажи предмет и место из текущей реплики. Предыдущие фразы уточняют, о ком речь, '
    'и не задают композицию. При переходе внутрь, к детали или в другое место создай новый план '
    'с соответствующим ракурсом. Ракурс из предыдущего кадра используй только при том же предмете и месте.'
    ' Назови постановку в view конкретно: широкий план в окружении, настольный макет в масштабе, '
    'пространственный разрез с целой частью объекта, крупный план узла или наблюдение за действием. '
    'Модель в мастерской должна читаться как предмет на столе по рукам, инструменту или кромке стола. '
    'Разрез покажи прямо в окружении, сохрани узнаваемую внешнюю часть и свяжи её с открытой внутренней. '
    'Чередуй планы по смыслу, используй контраст реалистичного фото и чистой локальной графики. '
    'Материалы и свет подбирай по месту действия. Убери обязательную сумрачность из кадров, где она ничего не объясняет.'
    ' Для процесса выбери «прозрачная 3D-схема потока», для скрытой структуры — «прозрачный 3D-разрез», '
    'для маршрута в рельефе — «изометрическая диорама». Указывай приём в asset.view. '
    'Показывай лишь связи и направления, которые есть в сценарии. Схематичные линии не изображают измеренные данные.'
    ' Связность: context_before и context_after уточняют, к кому относится реплика, но не переносят соседнее действие в кадр.'
    ' Если дан subject_anchor, используй его точное имя и тип для изображения этого объекта. В subject явно связывай деталь с носителем,'
    ' например крышку с корпусом машины, шлюз с плотиной, а находку со слоем раскопа. При смене героя, места, эпохи или состояния'
    ' заново назови то, что зритель должен увидеть. Сравнение, отрицание, прозвище и гипотеза не становятся видимым событием.'
    ' Если тип или владелец детали не ясны, выбери безопасный общий план подтверждённого действия без выдуманной привязки.'
    ' Одинаковая identity сохраняется для разных ракурсов, но один asset key допустим только для одного действия, состояния и композиции.'
)

def material_style(view):
    view = view.casefold()
    if re.search(r'диорам|изометри|diorama|isometric',view):
        return ('Isometric miniature terrain diorama on a clean pale background, legible terrain and relative scale. '
                'Highlight only the narrated route when it is specified. No lettering or numbers.')
    if re.search(r'прозрачн|transparent|x-ray|рентген|3d.?(?:разрез|схем)',view):
        return ('Explanatory 3D visualization on deep navy. Translucent cyan outer structure, selective amber illumination '
                'of the source-described interior or path. Render only the specified causal flow, with no invented '
                'parts or graph traces. No text, markings, numerals, legends or watermarks.')
    return STYLE

# Preserve modifiers, signed values and ranges as quoted, including non-breaking spaces.
_NUMBER = r'[+−-]?\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?'
_UNIT = (r'километр(?:а|ов|ы)?\s+в\s+час|метр(?:а|ов|ы)?\s+в\s+секунду|'
         r'км/ч|м/с²?|км²|м²|см²|мм|см|км|мкм|м|кг|мг|г|тонн(?:а|ы)?|человек(?:а)?|'
         r'километр(?:а|ов|ы)?|миллиметр(?:а|ов|ы)?|метр(?:а|ов|ы)?|'
         r'мегаватт(?:а|ов)?|киловатт(?:а|ов)?|кВт|МВт|Вт|°\s?[CFС]|%|процент(?:а|ов|ы)?|mm|cm|km|kg|mph|km/h')
_SCALE = r'(?:\s+тысяч(?:а|и|у)?|\s+миллион(?:а|ов)?)?'
_MEASUREMENT = re.compile(
    r'(?<![\w.,+−-])(?:(?:не превышает|не достигает|превышает|не более|не менее|не выше|не ниже|меньше|больше|более|менее|'
    r'около|почти|примерно|свыше|до|от|up to|about|at least|[≈<>≤≥])\s*)?'
    + _NUMBER + r'(?:\s*(?:[–—-]|до|to)\s*' + _NUMBER + r')?' + _SCALE
    + r'\s*(?:' + _UNIT + r')(?![\w/²³])', re.I)
_UNIT_AT = re.compile(r'(?<!\w)(?:'+_UNIT+r')(?![\w/²³])',re.I)
_QUALIFIER = re.compile(
    r'\b(?:не превышает|не достигает|не более|не менее|не выше|не ниже|около|примерно|'
    r'более|менее|свыше|почти)\s*$',re.I)


def source_measurement(narration):
    """Keep units, range/approximation and the original location of the phrase."""
    from .voice_numbers import FORMS, value
    values = [(m.group(), m.start(), m.end()) for m in _MEASUREMENT.finditer(narration)]
    for unit in _UNIT_AT.finditer(narration):
        if any(start <= unit.start() < end for _,start,end in values):
            continue
        before = narration[:unit.start()]
        run = re.search(r'(?:[а-яё]+\s+){1,9}$',before,re.I)
        if not run:
            continue
        words = list(re.finditer(r'[а-яё]+',run.group(),re.I))
        start_index = len(words)
        while start_index:
            token = words[start_index-1].group().casefold().replace('ё','е')
            if token not in FORMS or FORMS[token][1]:
                break
            start_index -= 1
        if start_index == len(words):
            continue
        start = run.start()+words[start_index].start()
        if re.search(r'\d\s*$',narration[:start]):
            continue
        number = value([w.group() for w in words[start_index:]])
        if number is None:
            continue
        qualifier = _QUALIFIER.search(narration[:start])
        display = (qualifier.group() if qualifier else '')+format(number, 'f').replace('.',',')+' '+unit.group()
        values.append((display,qualifier.start() if qualifier else start,unit.end()))
    if len(values) != 1:
        return None
    display,start,end = values[0]
    if len(display)>40 or re.search(r'(?:\d|\bне|\bnot|\bот|\bмежду|\bдо)\s*$',narration[:start],re.I):
        return None
    return display,start,end


def automatic_card(narration, headline):
    found = source_measurement(narration)
    if found is None:
        return '', ''
    value, start, end = found
    if re.search(r'\d', narration[:start] + narration[end:]):
        return '', ''
    caption = headline.strip() if len(headline) <= 70 and value.casefold() not in headline.casefold() else ''
    context = narration[max(0,start-90):start].casefold()
    quantity = re.search(
        r'\b(подводное водоизмещение|водоизмещение|толщин[ауы]|диаметр[аоум]*|масс[ауы]|'
        r'длин[ауы]|ширин[ауы]|глубин[ауы]|высот[ауы]|скорост[ьию])\b[^.!?;]{0,48}$',context
    )
    if quantity:
        from .science_explanatory import nominative
        caption = nominative(quantity[1]).capitalize()
    elif re.search(r'\b(?:служили|экипаж)\b[^.!?;]{0,42}$',context) and re.search(r'человек',value,re.I):
        caption = 'Экипаж'
    if re.search(r'\d', caption):
        caption = ''
    return (value, caption) if len(value) <= 40 else ('', '')


def prepare_overlay(plan, narration):
    """Add graphics to existing documentaries without changing their illustrations."""
    plan = dict(plan)
    if not plan.get('card_manual') and not plan.get('card_value') and not plan.get('card_caption'):
        plan['card_value'], plan['card_caption'] = automatic_card(narration, plan.get('headline',''))
    quote = plan.get('card_value')
    if quote and not plan.get('card_manual'):
        measurement = source_measurement(narration)
        if measurement and quote==measurement[0]:
            plan['documentary_card_offset'] = measurement[1]
            plan['card_fraction'] = min(.7, measurement[1]/max(1,len(narration)))

    # An explicit split into two products supports a branching diagram. This only
    # accepts the named inputs and outputs of the current narration.
    split = re.search(r'раздел[а-яё]*\s+(?:е[её]\s+)?на\s+кислород\s+и\s+водород\b',narration,re.I)
    if split and re.search(r'электролиз[а-яё]*\s+вод[а-яё]*',narration,re.I):
        plan['documentary_branch'] = ['Вода','Кислород','Водород']
        plan['documentary_branch_offset'] = split.start()
        plan['branch_fraction'] = min(.65,split.start()/len(narration))
    return plan


def _reveal(plan, name):
    aligned = plan.get(name+'_reveal_ms')
    return {'at_ms':aligned} if aligned is not None else {'at_fraction':plan.get(name+'_fraction',0)}


def montage_card(plan):
    value,caption=plan.get('card_value',''),plan.get('card_caption','')
    if not value and not caption:
        return None
    return {'kind':'measurement' if value else 'documentary', 'text':value or caption,
            'subtitle':caption if value else '', 'at_fraction':plan.get('card_fraction',0),
            **_reveal(plan,'card')}


def _branch_commands(plan):
    commands = [{'type':'rect','x':1220,'y':88,'w':634,'h':286,'color':'#131C26ED','fill':True,'width':1}]
    for label, x, y in zip(plan['documentary_branch'], (1255, 1590, 1590), (246, 190, 302)):
        commands.append({'type':'text','text':label,'x':x,'y':y,'size':32,'weight':600,
                         'color':'#FAF5ED','locked_typesetting':True})
    for y in (181,293):
        for x1,y1,x2,y2 in ((1388,231,1536,y),(1536,y,1561,y),(1547,y-10,1561,y),(1547,y+10,1561,y)):
            commands.append({'type':'line','x1':x1,'y1':y1,'x2':x2,'y2':y2,'width':5,'color':'#FFAA55'})
    for command in commands:
        command.update(_reveal(plan,'branch'))
    return commands


def compile_frame(plan):
    from .science_atlas_render import font, lines
    from .science_visual_render import compile_visual

    # Keep real comparisons, source-backed schemes and independent detail assets.
    side_panel = bool(plan.get('details') or plan.get('explanatory_scheme'))
    plan = compile_visual({**plan, 'composition_mode': 'explanatory' if side_panel else 'documentary',
                           'presentation_motion': 'none', 'text_animation': 'none'})
    plan['documentary_renderer_version'] = OVERLAY_VERSION
    commands = plan['commands']
    solo = len(plan.get('illustrations', [])) == 1 and not side_panel
    if solo:
        motion = plan['illustration_motion']
        strength = 0 if plan.get('annotations') or plan.get('elements') or plan.get('documentary_branch') else .055
        plan['illustration_motion'] = {**motion, 'strength':strength,
                                       'kind':'documentary_pull' if plan.get('function') in ('summary','transition') else 'documentary_push'}
        for command in commands:
            if command['type'] == 'image' and not plan.get('annotations'):
                command['rect'] = [0, 0, 1920, 1080]
    if plan.get('documentary_branch'):
        commands.extend(_branch_commands(plan))
    value = plan.get('card_value', '')
    caption = plan.get('card_caption', '')
    if plan.get('external_card') or (not value and not caption):
        return plan
    if not isinstance(value, str) or not isinstance(caption, str) or len(value) > 40 or len(caption) > 70:
        from .domain import DomainError
        raise DomainError('Плашка допускает до 40 знаков для значения и до 70 для подписи.')
    rows = []
    for content, size, weight, color in ((value, 64, 700, '#FFAA55'), (caption, 34, 500, '#FFFFFF')):
        while size > 16 and any(font(size, weight).getlength(word) > 780 for word in content.split()):
            size -= 2
        for row in lines(content, 780, size, weight) if content else ():
            rows.append((row, size, weight, color))
    if not rows:
        return plan
    width = max(font(size, weight).getlength(row) for row, size, weight, _ in rows) + 60
    height = 36 + sum(size * 1.25 for _, size, _, _ in rows)
    # Comparison labels occupy the bottom of both panels.
    y = 48 if plan['layout'] == 'comparison' else 1016 - height
    reveal = _reveal(plan,'card')
    for w, color in ((width, '#131C26ED'), (7, '#EE893B')):
        commands.append(dict(type='rect', x=64, y=y, w=w, h=height, color=color, fill=True, width=1, **reveal))
    baseline = y + 14
    for row, size, weight, color in rows:
        baseline += size
        commands.append(dict(type='text', text=row, x=92, y=baseline, size=size, weight=weight, color=color,
                             locked_typesetting=True, **reveal))
        baseline += size * .25
    return plan
