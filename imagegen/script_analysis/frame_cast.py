"""Who is seen in every single frame: the model decides, the code keeps and checks.

The two main passes describe the people and the scenes. The story is then cut
into frames by code, and code can only match words: in "a long way to Anna" it
meets a name and seats her on the ship. So the model that understands the story
names the frames where the people or the place CHANGE. The code holds that state
until the next change, which costs nothing and keeps a scene consistent, and
looks for contradictions with the text. Then the model reads the finished list
as an editor and returns corrections only; the code accepts a correction when
the text supports it, because an editor also breaks what was right. When a very long story leaves no
money for that, only the contradictions are asked again.

The whole analysis has a price ceiling: a request whose worst price does not fit
under it is not sent. Frames without an answer keep the free rules, and every
frame that still looks doubtful is named in the warnings, not hidden.
"""
import copy
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, ClassVar

from pydantic import BaseModel

from .cache import DiskCache, atomic_json
from .errors import AnalysisError, ProviderError
from .stats import PRICE, Stats, is_peak

VERSION = 'frame-cast/26'
START_KNOWN = {'frame-cast/19', 'frame-cast/20', 'frame-cast/21', 'frame-cast/22', 'frame-cast/23', 'frame-cast/24', 'frame-cast/25', VERSION}       # these asked where the opening and the lines about signs happen
PROLOGUE_KNOWN = {'frame-cast/17', 'frame-cast/18', *START_KNOWN}    # these asked who the unnamed people of the opening are
TIME_KNOWN = {'frame-cast/16', *PROLOGUE_KNOWN}        # these asked the whole story about the country and the years
READ_WELL = {'frame-cast/15', *TIME_KNOWN}     # these versions read the frames with the same questions: only what they lack is asked
QUESTIONS = 'frame-cast/12'      # raise it only when a question changes: until then paid answers are reused
ANALYSIS_LIMIT_USD = 0.04       # the user's ceiling for one analysis, all passes together
UNKNOWN_PLACE = 'Обстановка по исходному фрагменту'
BATCH = 60
MAX_REQUESTS = 40
CHECK_FRAMES = 40               # doubtful frames in one repeated question
CHECK_REQUESTS = 3
TOKENS_PER_FRAME = 60           # changes in about a third of frames, a visible action in every one
TOKENS_FOR_THINGS = 300         # looks of the recurring things, busy places
TOKENS_PER_SHORT_FRAME = 12     # changes only
TOKENS_PER_CHECK = 24
TOKENS_PER_REVIEW = 10          # corrections only: a small part of the frames
TOKENS_PER_REWRITE = 26         # corrections and new actions for the weak frames
TOKENS_PER_RETRY = 90           # a broken answer is asked again in halves, with more room
FILL_FRAMES = 40                # frames without a line for the artist in one repeated question
FILL_LAST = 5                   # and the last ones a few at a time
FILL_AGAIN = 12                 # what is still empty is asked in small parts: the same question gets the same answer
SMALLEST_PART = 16              # a spoiled answer is asked again in halves down to this
ONE_TIME_FRAMES = 30            # a story this short has one answer about its time, a longer one is asked separately
OPENING = 30                    # a prologue speaks of people without their names
FATES = 40                      # lines about deaths and escapes the prologue is compared with
TOKENS_PER_LINE_AGAIN = 50      # the last question about a few empty frames has room for every line
TOKENS_PER_LINE = 30            # one line for the artist and nothing else; a cut-off answer keeps its whole lines
LONG_OUTLINE = 15000            # characters: above it only the lines that tell who, when and what became of them are sent
TIME_CHARS = 80                 # of every frame in the question about country and time
LONG_CAST = 40                  # so many people: those the story never shows or names are left out of the questions
LATER_USD = .005                # in a long story: kept for the doubtful frames, the country, the years and the opening
WEAK_FRAMES = 20                # new actions asked for in one part
CHARS_PER_TOKEN = 2.4           # Russian text; low on purpose, the estimate must not be short
GAP = 3                         # a person missing for so few frames has not left
STALE = 15                      # so many frames without any word about the people held in view

RULES = """Видимый — тот, чьё тело находится в этом месте сейчас. Имя в тексте ещё не присутствие: в «впереди был путь к сестре» виден путник, но не сестра; в «он вспомнил отца» виден тот, кто вспоминает.
«Он», «вы», «герой», «король», «отец» и обрывки фраз раскрывай по соседним кадрам. «Вы» и «мы» в рассказе — это главный герой: он виден, пока рассказ идёт о его поступках, мыслях и ощущениях.
Метки, слитно, если нужны: "+" — видны и безымянные люди, толпа, войско; "p" — показываем само прошлое событие, видны его участники, а не рассказчик (воображаемый разговор, мечта, совет, предположение и «представьте» — не прошлое); "@4" — действие идёт не в месте сцены (оно после #), а в месте 4 из списка мест; ставь её каждый раз, когда герой уже дома, на улице, в пути или в другом помещении. "@0" — место, которого в списке нет. Мимолётное упоминание прошлого или далёкого места — это ещё текущая сцена. Умершие видны только с "p".
Кто работает на этом месте (продавец за прилавком, врач в кабинете, водитель за рулём), виден всё время, пока действие идёт у его рабочего места, даже если текст о нём молчит; безымянного вместо него не ставь.
Пример или сравнение из другой ситуации («так бывает в разговоре», «однажды в детстве») показывай как ту ситуацию: её место ("@N" или "@0") и её участники, а не люди текущей сцены.
Если видны лишь предметы или место, список людей пуст."""
PROMPT = """Ты режиссёр раскадровки. Отметь, с каких кадров МЕНЯЕТСЯ то, кого и где видит зритель.
Верни JSON {"f":[[1,[1]],[8,[1,5],"+"],[12,[3],"p@4"],[13,[1,5],"+"]],"a":[[1,"Путник сидит у борта, на коленях кожаная сумка"]],"o":[["кожаная сумка","тёмно-коричневая, с медной пряжкой"]],"b":[2],"l":[[40,3,"девочка пяти лет, ночная рубашка"]],"e":"страна, годы"}.
f — перемены: номер кадра, номера видимых людей, метки. Запись действует на все следующие кадры до новой записи, поэтому кадры без перемен не пиши. Обязательно дай запись для первого кадра и для первого кадра после каждой строки #. Если перемена на один кадр, следующей записью верни прежний состав.
""" + RULES
COUNTRY = """e — страна и годы этих кадров до 6 слов («Англия, 1890-е»), не жанр и не вид рассказа, без имён и событий. Страну бери из текста, мест и имён героев, а не из языка рассказа: Джон Миллер и шериф — «США, …», Вера Климова — «Россия, …». У известных героев книг, игр и фильмов — страна их мира. Вымышленный мир назови его именем. Не ясна — не пиши."""
ACTIONS = """
a — для КАЖДОГО кадра: что видно глазами, 6–12 слов, один застывший миг, а не цепочка действий. Художник не читал историю и увидит только эту строку, поэтому:
— пиши, кто что делает и с чем; людей зови как в списке, безымянных — по роли («двое взрослых»); упомянуты могут быть только видимые в этом кадре;
— предмет называй полностью и всегда одинаково: не «коробка», а «коробка конфет»; не «письмо», а «письмо от брата»;
— переносный смысл переводи в видимое: «споткнётся о другое» — не падение, а растерянный взгляд; мысль — в жест, лицо или предмет;
— покажи именно эту строку рассказа, а не общий вид места; событий не выдумывай. Соседним кадрам давай разные действия: жест, взгляд, предмет крупно; «стоит» и «смотрит» не повторяй;
— ведущего, камеру, экран зрителя и просьбы подписаться не показывай: покажи героя или предмет истории.
o — до 5 предметов, которые в этих кадрах видны не раз: название ровно как в a и постоянный вид до 7 слов (цвет, форма, материал), без противоречий с текстом. Людей и мебель не пиши.
b — номера мест, где вокруг обычно есть посторонние люди: магазин, вокзал, площадь, трактир.
l — человек из списка выглядит не как обычно: он здесь ребёнок, младенец или старик, ранен, переодет. Номер кадра, номер человека, вид до 8 слов, начиная с возраста. Действует до конца сцены (до следующей строки #); в новой сцене повтори. Обычный вид не пиши.
""" + COUNTRY
NO_ACTIONS = '\n' + COUNTRY + '\nПоля a, o, b и l верни пустыми.'
CHECK = """Ты проверяешь раскадровку. В кадрах с пометкой ? состав людей или место спорит с текстом. Реши каждый такой кадр заново по тексту и соседям.
Верни JSON {"f":[[8,[1,5],"+"]],"a":[]}: только кадры с пометкой ?, каждый ровно один раз: номер, номера видимых людей, метки. В скобках указан нынешний состав; если он верен, повтори его.
""" + RULES
REVIEW = """Ты редактор раскадровки. Она почти готова, найди в ней ошибки. Строка = задаёт, кто виден и где, для всех кадров под ней, до следующей строки =.
Иди по кадрам подряд и для каждого спроси: где сейчас герой, если читать текст как историю? Кто на самом деле рядом с ним? Частые ошибки:
— герой уже вышел, идёт домой или дома, а место осталось прежним, и рядом остались люди из прежнего места;
— действие ещё идёт в прежнем месте, а кадр уже перенесён в следующее;
— место из другого города или другого времени жизни: герой ещё на свободе, а место — тюрьма; живёт в Москве, а место — квартира, куда переедет позже;
— человек, который действует в тексте, не указан; или указан тот, о ком только говорят;
— воображаемая сцена, совет или общее рассуждение помечены как прошлое событие;
— строка после → (её нарисует художник) спорит с людьми или местом кадра.
Верни JSON {"f":[[8,[1]],[12,[1,2],"@1"]],"a":[[8,"Путник ставит сумку на кухонный стол"]]}. f — только исправления: номер кадра, номера видимых людей, метки. Исправление действует и на следующие кадры до новой строки = или нового исправления; если ошибка кончилась раньше, следующей записью верни верный состав. Кадры с пометкой ? спорные: по каждому дай ответ, даже если он прежний. Верное не трогай.
a — новая строка для каждого кадра с пометкой ! (её нет или она повторяет соседнюю) и для кадра, где прежняя после твоего исправления неверна: что видно глазами, 6–12 слов, один миг, люди как в списке и только видимые в кадре, действие не такое, как у соседей, событий не выдумывай. Остальные строки не переписывай.
Если всё верно, верни {"f":[],"a":[]}.
""" + RULES
FILL = """Ты режиссёр раскадровки. У кадров с пометкой ! нет строки для художника. Напиши её для КАЖДОГО такого кадра, ни одного не пропусти.
Строка = задаёт, кто виден и где, для кадров под ней. После → стоят готовые строки соседних кадров: их не меняй и не повторяй.
Верни JSON {"f":[],"a":[[8,"Путник ставит сумку на кухонный стол"]]}: номер кадра и строка. Что видно глазами, 6–12 слов, один застывший миг; люди как в списке и только видимые в кадре; предмет называй полностью; мысль переводи в жест, лицо или предмет; ведущего, камеру и просьбы подписаться не показывай, покажи героя или предмет истории; событий не выдумывай."""
WHEN = """Ты художник-постановщик. Раздели историю на отрезки по стране и времени действия, чтобы машины, одежда, дома и вывески в кадрах были верными.
Верни JSON {"f":[],"e":[[1,"Англия, 1890-е"],[14,"США, 1998 год"]]}. e — по записи на каждую строку # (новое место): номер первого кадра под ней, страна этого места и годы, до 6 слов, без имён и событий. Если год или страна меняются внутри места, добавь запись и там.
Страну бери из мест, событий и имён, а не из языка рассказа. У известных книг, игр и фильмов — страна и годы их мира. Если год не назван, выведи десятилетие из хода истории. Вымышленный мир опиши видом: «средневековое фэнтези».
В длинной истории показаны не все строки, номера кадров идут с пропусками. Мимолётное упоминание другого года или места ничего не меняет. Рассуждения рассказчика остаются в том времени, о котором он говорит."""
WHO = """Ты редактор раскадровки. Вступление рассказа говорит о людях, ещё не называя их. Определи по их судьбам, о ком каждая строка с пометкой ?.
Верни JSON {"k":[["первый: сгорел в доме",5],["второй: утонул",4]],"f":[[1,[5,4]],[2,[4]],[8,[]]],"l":[[3,1,"глубокий старик, седой"]]}, ключи в этом порядке.
k — сначала сопоставь: каждого безымянного из вступления («один», «второй», «третий», «тот, кого он создал») и номер человека, чья судьба в строках «Судьбы» такая же. Порядок знакомства с героями дальше может быть другим.
f — затем по записи на каждый кадр с пометкой ?: номера всех, о ком эта строка и кого надо нарисовать, по сопоставлению из k. Строка сразу о нескольких — перечисли их всех. Чужие люди, толпа, предметы, природа, слова рассказчика к зрителю — список пуст.
l — если человек в этом кадре намного старше или моложе обычного, ранен или переодет: номер кадра, номер человека, вид до 8 слов."""
START = """Ты художник-постановщик. Ответь на два вопроса об истории.
Верни JSON {"f":[],"e":[[1,"кабинет директора, США, 1960-е"],[7,"джунгли, Африка, 1966 год"]],"o":[["роза","эмблема партии: красная роза в белом круге"]]}.
e — вступление. Рассказчик часто сначала обобщает всю историю, забегает вперёд или говорит со зрителем, и только потом начинает первую сцену. Такие строки происходят не там, где первая сцена. И посреди рассказа он отвлекается: «потом этот знак будет висеть в аптеках» — это уже аптека, а не место сцены. По записи на каждую строку с пометкой ?, для которой место или время после «сейчас» неверны: номер, место, страна, годы — до 8 слов, без имён.
У каждой строки своё событие. Найди в списке мест, где и когда оно случилось с этими людьми: смерть героя — там, где он умер, поход — там, куда шли. Место — такое, которое можно нарисовать: «лаборатория», «улица города», «зал заседаний». Не пиши «вся история» или «корпорация»; для строки обо всём сразу выбери подходящее ей место в главной стране истории.
Не пиши строки, которые правда происходят там, где указано: строка сама называет это место, или с неё начинается первая сцена («начнём с человека в снегу»). Таких ошибок нет — e пуст.
o — слова, которые звучат как предмет или существо, но в этой истории всегда означают знак: эмблему, логотип, герб. Само слово без прилагательных и из каких фигур и цветов состоит знак, до 10 слов. У известных книг, игр и фильмов — вид знака из их мира. Обычные вещи не пиши; нет таких слов — o пуст."""
SIGN = 'знак: '         # how a thing that is only an emblem is kept among the recurring things
MARKS = re.compile(r'(?=[+p@]|$)\+?p?\+?(?:@(\d+))?\+?p?\+?')


class Answer(BaseModel):
    """Loose on purpose: one odd row must not cost the other sixty. `_accept` checks each."""
    f: list[Any]
    a: list[Any] = []
    o: list[Any] = []
    b: list[Any] = []
    l: list[Any] = []
    e: Any = ''


class WholeStory(Answer):
    """Every row is about its own frame, so an answer cut off in the middle is good up to that point."""
    single_frames: ClassVar[bool] = True


def _line(value):
    return ' '.join(str(value or '').split())


from ..story_era import told as told_era


def _accept(answer, numbers, people, places):
    """({frame: (seen, marks)}, {frame: action}, things, busy places, looks, era); a doubtful row is dropped, not guessed."""
    found, repeated = {}, set()
    for row in answer.f:
        if not isinstance(row, list) or not 2 <= len(row) <= 3 or type(row[0]) is not int:
            continue
        n, seen, marks = row[0], row[1], row[2] if len(row) > 2 else ''
        if n in found:
            repeated.add(n)
        if (n in numbers and isinstance(seen, list) and isinstance(marks, str) and all(type(i) is int for i in seen) and set(seen) <= people
                and len(set(seen)) == len(seen) and (mark := MARKS.fullmatch(marks))
                and (not mark[1] or int(mark[1]) <= places)):
            found[n] = (tuple(seen), marks)
    actions = {row[0]: _line(row[1])[:160] for row in answer.a
               if isinstance(row, list) and len(row) == 2 and type(row[0]) is int and row[0] in numbers and isinstance(row[1], str) and row[1].strip()}
    things = [[_line(row[0])[:50], _line(row[1])[:80]] for row in answer.o[:5] if isinstance(row, list) and len(row) == 2 and all(isinstance(v, str) for v in row)]
    busy = [i for i in answer.b if type(i) is int and 1 <= i <= places]
    looks = [[row[0], row[1], _line(row[2])[:90]] for row in answer.l if isinstance(row, list) and len(row) == 3
             and type(row[0]) is int and row[0] in numbers and type(row[1]) is int and row[1] in people and isinstance(row[2], str)]
    # One line for all these frames, or the frames where the country and the time change.
    told = [[min(numbers), answer.e]] if isinstance(answer.e, str) and numbers else answer.e if isinstance(answer.e, list) else []
    era = [[row[0], _line(row[1])[:60]] for row in told if isinstance(row, list) and len(row) == 2 and type(row[0]) is int
           and row[0] in numbers and isinstance(row[1], str) and told_era(row[1])]
    return {n: row for n, row in found.items() if n not in repeated}, actions, things, busy, looks, era


class _Story:
    """The analysis as numbered people, places, scenes and frames."""

    def __init__(self, result):
        self.frames = result['scenes']
        self.characters = result['characters']
        self.places = result.get('locations') or []
        # "The laboratory of umbrella" of a scene is "the laboratory of Umbrella" of the list: one capital letter lost the place.
        same = lambda name: _line(name).casefold().replace('ё', 'е')
        listed = {same(l['name']): l['name'] for l in self.places}
        self.episodes = [{**e, 'location': listed.get(same(e.get('location')), e.get('location'))}
                         for e in ((result.get('diagnostics') or {}).get('storyboard') or {}).get('semantic_episodes') or []]
        self.numbers = {c['name']: n for n, c in enumerate(self.characters, 1)}
        # The same in every request, so it goes first and is read from the prefix cache.
        # A bare name does not tell "Rhaegar's son" from the boy who only calls himself so.
        size = 90 if len(self.characters) <= 15 else 45
        about = lambda c: _line('; '.join([*[a for a in (c.get('aliases') if isinstance(c.get('aliases'), list) else []) if a != c['name']][:2], _line(c.get('description'))]))[:size].strip('; ')
        self.registry = 'Люди:\n' + '\n'.join(f'{n} {name}' + (f' — {text}' if (text := about(self.characters[n - 1])) else '')
                                              for name, n in self.numbers.items() if n not in self.unseen())
        if self.places:
            self.registry += '\nМеста:\n' + '\n'.join(f"{n} {_line(l['name'])}" for n, l in enumerate(self.places, 1))

    def unseen(self):
        """In a long list: whoever no frame, scene or line knows. "People who knew Haldon" is paid for in every question."""
        if len(self.characters) <= LONG_CAST:
            return set()
        if not hasattr(self, '_unseen'):
            from ..entity_identity import mentions
            known = {name for scene in (*self.frames, *self.episodes) for name in scene.get('characters') or []}
            for frame in self.frames:
                known |= {self.characters[i]['name'] for i, _, _ in mentions(_line(frame.get('source_quote')), self.characters, [])}
            self._unseen = {n for name, n in self.numbers.items() if name not in known}
        return self._unseen

    def group(self, i):
        from ..subject_policy import enrich, requires_portrait
        return not requires_portrait(enrich([self.characters[i - 1]])[0])

    def text(self, n):
        return _line(self.frames[n - 1]['source_quote'])

    def scene(self, n):
        return (self.frames[n - 1].get('storyboard_frame') or {}).get('semantic_episode')

    def episode(self, n):
        index = self.scene(n)
        return self.episodes[index - 1] if type(index) is int and 1 <= index <= len(self.episodes) else {}

    def starts(self, n):
        return n == 1 or self.scene(n) != self.scene(n - 1)

    def title(self, n):
        known = self.episode(n)
        cast = ','.join(str(self.numbers[p]) for p in known.get('characters') or [] if p in self.numbers)
        return f"# {_line(known.get('location'))}; участники сцены: {cast or 'нет'}"

    def batches(self):
        """(doubtful frames, frame numbers, request text): the money may end before the frames do."""
        for start in range(1, len(self.frames) + 1, BATCH):
            rows, doubt = list(range(start, min(start + BATCH, len(self.frames) + 1))), 0
            for n in rows:
                named = set(self.frames[n - 1].get('characters') or [])
                doubt += not named or not named <= set(self.episode(n).get('characters') or [])
            yield doubt, rows, self.part(rows)

    def part(self, rows):
        lines = []
        for n in rows:
            if n == rows[0] or self.starts(n):
                lines.append(self.title(n))
            lines.append(f'{n} {self.text(n)}')
        before = ' '.join(self.text(n) for n in range(max(1, rows[0] - 4), rows[0]))
        return '\n'.join(filter(None, [self.registry, before and 'Перед этим: ' + before, 'Кадры:', *lines]))

    def review(self, numbers, state, doubtful, actions=None, weak=()):
        actions = actions or {}
        names = [_line(l['name']) for l in self.places]
        lines, last = [], None
        for n in numbers:
            if n == numbers[0] or self.starts(n):
                lines.append(self.title(n))
                last = None
            if n in state and state[n] != last:
                last = state[n]
                name = _place(self, n, last[1])
                where = f'{names.index(_line(name)) + 1} {_line(name)}' if name and _line(name) in names else 'другое место'
                lines.append('= люди: ' + (','.join(map(str, last[0])) or 'нет') + ('; и безымянные' if '+' in last[1] else '')
                             + f'; место: {where}' + ('; прошлое' if 'p' in last[1] else ''))
            lines.append(f"{n}{'?' if n in doubtful else ''}{'!' if n in weak else ''} {self.text(n)}" + (f' → {actions[n]}' if n in actions else ''))
        before = ' '.join(self.text(n) for n in range(max(1, numbers[0] - 3), numbers[0]))
        after = ' '.join(self.text(n) for n in range(numbers[-1] + 1, min(len(self.frames), numbers[-1] + 2) + 1))
        return '\n'.join(filter(None, [self.registry, before and 'Перед этим: ' + before, 'Кадры:', *lines, after and 'Дальше: ' + after]))

    def nameless(self):
        """Frames of the prologue whose text names nobody."""
        from ..entity_identity import mentions
        last = len(self.frames)
        return [n for n in range(1, last + 1) if n <= min(OPENING, max(5, last // 4)) and not mentions(self.text(n), self.characters, [])]

    def fates(self, state, asked):
        """The unnamed lines of the prologue and what becomes of everybody: names only, no other story to pay for."""
        from ..entity_identity import mentions
        told = [n for n in range(1, len(self.frames) + 1) if n not in asked and _FATE.search(self.text(n))]
        told.sort(key=lambda n: (not mentions(self.text(n), self.characters, []), -n))      # a name says most, the summary at the end too
        cut = lambda text: text if len(text) <= 130 else text[:130].rsplit(' ', 1)[0] + '…'
        who = lambda n: f" ({','.join(map(str, state[n][0]))})" if n in state and state[n][0] else ''
        return '\n'.join(['Люди:', *(f'{i} {name}' for name, i in self.numbers.items()), 'Судьбы (в скобках — кто в кадре):',
                          *(f'{n}{who(n)} {cut(self.text(n))}' for n in sorted(told[:FATES])), 'Кадры:', *(f'{n}? {self.text(n)}' for n in sorted(asked))])

    def opening(self, state):
        """The first frames as long as they stay in the place of the very first one."""
        size = min(OPENING, len(self.frames), max(5, len(self.frames) // 4))
        moved = {n for n in range(1, size + 1) if (self.frames[n - 1].get('frame_cast') or {}).get('opened')}      # by an earlier run
        here = next((_place(self, n, state[n][1]) for n in range(1, size + 1) if n in state and n not in moved), None)
        found = []
        for n in range(1, size + 1):
            if n not in state or n not in moved and _place(self, n, state[n][1]) != here:
                break
            found.append(n)
        return found

    def start(self, state, asked, era):
        """Where the story goes and the lines that may not belong to the place they stand in."""
        places, last = [], None
        name = lambda i: self.characters[i - 1]['name']
        for n in sorted(state):
            now = _line(_place(self, n, state[n][1])), era.get(n, '')
            if now != last and any(now):
                places.append((f"{n} {'; '.join(v for v in now if v)}", []))
                last = now
            if places:
                places[-1][1].extend(i for i in state[n][0] if i not in places[-1][1])
        places = [text + (f" ({', '.join(map(name, seen[:4]))})" if seen else '') for text, seen in places[:40]]
        lines, last = [], None
        for n in sorted(asked):
            now = '; '.join(v for v in (_line(_place(self, n, state[n][1])), era.get(n, '')) if v)
            lines += [f'(сейчас: {now})'] if now != last else []
            lines.append(f"{n}? {self.text(n)}" + (f" [{', '.join(map(name, state[n][0]))}]" if state[n][0] else ''))
            last = now
        return '\n'.join(['Места и годы по ходу истории:', *places, 'Кадры:', *lines])

    def emblems(self, state):
        """The lines about a sign and the two after each: there the narrator tends to leave the scene."""
        found = [n for n in sorted(state) if _EMBLEM.search(self.text(n))][:10]
        return sorted({i for n in found for i in (n, n + 1, n + 2) if i in state})

    def outline(self, state, asked=()):
        """The whole story in short lines, with the place whenever it changes: enough to tell the country and the years."""
        from ..entity_identity import mentions
        lines, last = [], None
        brief = sum(min(len(self.text(n)), TIME_CHARS) for n in range(1, len(self.frames) + 1)) > LONG_OUTLINE
        for n in range(1, len(self.frames) + 1):
            if brief and n not in asked and not self.starts(n) and not _TELLING.search(self.text(n)) and not mentions(self.text(n), self.characters, []):
                continue
            place = _place(self, n, state[n][1]) if n in state else self.episode(n).get('location')
            text = self.text(n)
            text = text if len(text) <= TIME_CHARS or n in asked else text[:TIME_CHARS].rsplit(' ', 1)[0] + '…'
            seen = ','.join(map(str, state[n][0])) if n in state else '?'
            lines.append((f'# {_line(place)}\n' if place and place != last else '') + f"{n}{'?' if n in asked else ''} ({seen}) {text}")
            last = place or last
        return self.registry + '\nКадры:\n' + '\n'.join(lines)

    def unwritten(self, part, state, actions, spots=None, late=None, absent=None):
        """The frames that need a line, with the names of those seen and the lines beside them: no registry to pay for."""
        lines, last = [], None
        for n in sorted({i for n in part for i in (n - 1, n, n + 1) if i in state}):
            if n not in part:
                lines += [f'{n} → {actions[n]}'] if n in actions else []
                continue
            seen, marks = state[n]
            here = (', '.join(self.characters[i - 1]['name'] for i in seen) or 'никого из героев') + ('; и безымянные' if '+' in marks else '') \
                + (f'; место: {_line(place)}' if (place := (spots or {}).get(n) or _place(self, n, marks)) else '') + ('; прошлое' if 'p' in marks else '') \
                + (f"; уже нет в живых: {', '.join(self.characters[i - 1]['name'] for i in sorted(late[n]))}" if n in (late or {}) else '') \
                + (f"; здесь их нет: {', '.join(self.characters[i - 1]['name'] for i in sorted(absent[n]))}" if n in (absent or {}) else '')
            if here != last or n - 1 not in part:
                lines.append('= видны: ' + here)
                last = here
            lines.append(f'{n}! {self.text(n)}')
        return 'Кадры:\n' + '\n'.join(lines)

    def question(self, doubtful, state):
        lines, shown = [], set()
        for n in doubtful:
            for i in range(max(1, n - 3), min(len(self.frames), n + 1) + 1):
                if i in shown:
                    continue
                if not shown or i - 1 not in shown or self.starts(i):
                    lines.append(self.title(i))
                shown.add(i)
                people = ','.join(map(str, state[i][0])) if i in state else ''
                lines.append(f"{i}{'?' if i in doubtful else ''} ({people}) {self.text(i)}")
        return '\n'.join([self.registry, 'Кадры:', *lines])


_EMBLEM = re.compile(r'(?<!\w)(?:эмблем\w*|логотип\w*|символ\w*|герб\w{0,3}|знак\w{0,3}|emblem\w*|logo\w*|symbol\w*|crest)(?!\w)', re.I)
# A date or somebody's fate: with the names it is what the country, the years and the people of a prologue are told by.
_TELLING = re.compile(r'(?<!\w)(?:год[аоуы]?\w{0,2}|лет|век\w{0,3}|спустя|тысяч\w+|[12]\d{3}|войн\w+|умер\w*|умира\w+|погиб\w*|уби\w+|застрел\w+|казн\w+|смерт\w+|'
                      r'years?|century|war|died|dead|killed|murdered|shot)(?!\w)', re.I)
_FATE = re.compile(r'(?<!\w)(?:умер\w*|умира\w+|погиб\w*|убит\w*|убил\w*|убива\w+|застрел\w+|расстрел\w+|выстрел\w*|казн\w+|смерт\w+|мертв\w*|мёртв\w*|тело|пережил\w*|выжил\w*|инвалидн\w+|'
                   r'died|dies|dead|death|killed|murdered|shot|survived|wheelchair)(?!\w)', re.I)
_BEFORE = re.compile(r'(?<!\w)(?:к|ко|о|об|обо|про|для|ради|без|до|против|из-за|с|со|у|от|на|в|за|по|при|над|под|перед|между|'
                     r'если|to|towards?|about|for|without|against|of|with|from|by|if)\s+(?:\w+\s+)?$', re.I)


def acting(text, characters):
    """Names that do something here: subject of a verb, not a goal, topic or owner."""
    from ..entity_identity import mentions, presence_kind
    from ..named_event_coverage import _morph
    morph = _morph()
    result = set()
    for index, a, b in mentions(text, characters, []):
        if presence_kind(text, a, b) != 'physical' or _BEFORE.search(text[:a]):
            continue
        after = re.match(r'\s+(?:(?:не|уже|снова|тоже|молча|тихо|сам|сама)\s+)?(\w+)', text[b:])
        if not after:
            continue
        if morph:
            name = re.match(r'\w+', text[a:b])
            # The registry keeps names in the nominative; the dictionary does not know them all.
            own = name[0].casefold() in re.findall(r'\w+', characters[index]['name'].casefold())
            if (not own and not any('nomn' in p.tag for p in morph.parse(name[0]) if p.score >= .3)
                    or morph.parse(after[1])[0].tag.POS != 'VERB'):
                continue
        elif not re.search(r'(?:л|ла|ли|лся|лась|ет|ит|ed|s)$', after[1]):
            continue
        result.add(characters[index]['name'])
    return result


# In the line for the artist a person named after these is remembered, awaited or absent, not seen.
_UNSEEN = re.compile(r'(?<!\w)(?:не\s+(?:глядя|смотрит|видит|замеча\w+)\s+на?|не\s+вид\w+|без|нет|вместо|о|об|обо|про|от|для|кроме|фото\w*|портрет\w*|вспомин\w+|вспомни\w*|дума\w+|'
                     r'мечта\w+|представля\w+|жд[её]т|ожида\w+|ищет|ищут|зов[её]т|пишет|звонит|скуча\w+|without|about|not|remember\w*|imagin\w+|awaits?|misses)\s+(?:\w+\s+)?$', re.I)
_FACING = re.compile(r'(?<!\w)(?:(?:смотр|гляд|взгля|взирает|оборач|огляд|указыв|показыв|крич|кивает|улыба|маш|наставля|направля)\w*\s+(?:\w+\s+)?(?:на|к)|рядом\s+с|(?:перед|возле|напротив|between|beside|next\s+to|(?:looks?|points?|smiles?)\s+at))\s+$', re.I)


# "На сестру Алексию": the word between the preposition and the name only says who she is to him.
_WORD_BEFORE = re.compile(r'(\w+)\s+$')
_KIN_WORD = re.compile(r'(?:сест[её]?р|брат|от[её]?ц|мат[ье]|доч|сын|муж|жен|друг|подруг|учител|ученик|учениц|девочк|мальчик|граф|доктор|профессор|sister|brother|father|mother|son|daughter|wife|husband)\w*$', re.I)
# "Глаза Маркуса открываются", "тело Маркуса": a part of him is him, and only his portrait knows that face.
_PART = re.compile(r'(?<!\w)(?:тел[оауе]|тел[оа]м|труп\w{0,2}|лиц(?:о|а|у|ом|е)|глаз(?:а|ах|ами)?|рук[аиу]|ладон[ьи]|пальцы|спина)\s+$', re.I)


def _same_case(one, two):
    """Two words side by side name one person: "сестру Алексию", not "сестру Алексии"."""
    from ..named_event_coverage import _morph
    morph = _morph()
    cases = lambda word: {p.tag.case for p in morph.parse(word) if p.tag.POS == 'NOUN' and p.tag.number == 'sing'}
    return bool(morph and cases(one) & cases(two))


def visible(action, characters):
    """Whom the line for the artist puts in view: "the cashier beside him" has no verb, yet she is drawn."""
    from ..entity_identity import mentions, presence_kind
    from ..named_event_coverage import _morph
    morph = _morph()
    result = acting(action, characters)
    for index, a, b in mentions(action, characters, []):
        before = action[:a]
        if _PART.search(before) and not re.search(r'(?:портрет|фото|снимок|снимк|стату|маск)', before, re.I):
            result.add(characters[index]['name'])
            continue
        if (kin := _WORD_BEFORE.search(before)) and _KIN_WORD.match(kin[1]) and _same_case(kin[1], re.match(r'\w+', action[a:b])[0]):
            before = before[:kin.start()]
        if presence_kind(action, a, b) != 'physical' or _UNSEEN.search(before):
            continue
        name = characters[index]['name']
        if _FACING.search(before):
            result.add(name)
        elif morph:
            word, previous = re.match(r'\w+', action[a:b]), re.search(r'(\w+)\s+$', before)
            own = word[0].casefold() in re.findall(r'\w+', name.casefold())
            tag = morph.parse(previous[1])[0].tag if previous else None
            if tag and tag.POS in ('VERB', 'GRND', 'INFN'):
                result.add(name)            # "asks the cashier"
            elif not (tag and tag.POS in ('NOUN', 'PREP')) and (own or any('nomn' in p.tag for p in morph.parse(word[0]) if p.score >= .3)):
                result.add(name)            # "the buyer and the cashier at the till"
    return result


def _spread(rows, numbers, story, state):
    """Hold every change until the next one. Frames before the first row stay undecided."""
    current = None
    for n in numbers:
        current = rows.get(n, current)
        if current is not None:
            state[n] = current


_PERSON = re.compile(r'(?<!\w)(?:вы|вас|вам|вами|ваш\w*|мы|нас|нам|он|она|они|его|её|ему|ей|им|человек\w*|люд\w+|you|your|we|he|she|they|his|her|people|person)(?!\w)', re.I)
# Only the studio itself: a prison cell, a signed treaty and a stair leading down belong to stories.
_STUDIO = re.compile(r'(?<!\w)(?:(?:смотр|гляд|взгляд|говор|обраща|улыба|маш)\w*[^.,;]{0,25}\sв\s+камеру|перед\s+камерой|ведущ(?:ий|его|ему|им)(?!\w)(?!\s+(?:в|во|к|ко|на|из|от|через|под)\s)|'
                     r'экран\w*\s+зрител\w+|зрител(?:ю|ям)(?!\w)|подпи(?:саться|шитесь|шись|сывайтесь|сывайся|сывается\s+на)|подпис(?:ка|ку|ки|ке|чик\w*)(?!\w)|'
                     r'(?:at|into|to|faces)\s+the\s+camera|subscrib\w+|viewers?(?!\w))', re.I)


# Everyday words for a place that differ from its name in the list. They only raise a question.
_USUAL_PLACES = (
    (re.compile(r'(?<!\w)(?:дома|на\s+кухн[ею]|чайник|at\s+home|in\s+the\s+kitchen|kettle)(?!\w)', re.I),
     re.compile(r'\b(?:дом|квартир\w*|кухн\w*|комнат\w*|home|house|flat|apartment|kitchen)\b', re.I)),
    (re.compile(r'(?<!\w)(?:на\s+улиц[еу]|по\s+улице|по\s+дороге|outside|down\s+the\s+street|on\s+the\s+way)(?!\w)', re.I),
     re.compile(r'(?<!тюремный\s)(?<!prison\s)\b(?:улиц\w*|дорог\w*|двор|street|road|yard)\b', re.I)),
)
# People the text mentions beside the cast: the frame may not say "nobody else".
_OTHERS = re.compile(r'(?<!\w)(?:люд(?:и|ей|ям|ьми|ях)|очеред(?:ь|и)|толп\w+|дет(?:и|ей|ям|ьми)|реб[её]н(?:ок|к\w+)|прохож\w+|окружающ\w+|'
                     r'сосед(?:и|ей|ям|ями)|гост(?:и|ей|ям|ями)|neighbou?rs|guests|'
                     r'кто-то|следующ(?:ий|его)(?!\s+(?:раз|день|дня|год|месяц|шаг|этап|час|вечер|вопрос|кадр))|people|crowd|queue|children|child|someone|passers?-by|the\s+next\s+one)(?!\w)', re.I)


# These may be the very people of the cast: "the friends sat down" next to two of them adds nobody.
_KIN = re.compile(r'(?<!\w)(?:взрослы[ехм]\w*|родител\w+|друз\w+|adults|parents|friends)(?!\w)', re.I)


def _strangers(text, seen):
    return bool(_OTHERS.search(text) or len(seen) < 2 and _KIN.search(text))


_HOME, _STREET = _USUAL_PLACES[0][1], _USUAL_PLACES[1][1]
# A town or a district has streets and homes of its own: "in the street" does not take anybody out of it.
_TOWN = re.compile(r'(?:\w+\s+)?(?:город\w*|столица|село|деревня|посёлок|поселок|(?:\w+\s+)?район|квартал|town|city|village|capital|district)(?!\w)', re.I)
_PRISON = re.compile(r'(?<!\w)(?:тюрьм\w*|острог\w*|темниц\w*|каземат\w*|изолятор\w*|prison|jail|dungeon)(?!\w)', re.I)
_CELL = re.compile(r'(?<!\w)(?:в\s+(?:\w+\s+)?(?:камере|темнице|тюрьме|каземате)|in\s+(?:\w+\s+)?(?:cell|prison|jail))(?!\w)', re.I)
_FROM_PLACE = re.compile(r'(?<!\w)(?:из|от|о|об|про|к|до|мимо|from|about|to)\s+(?:\w+\s+)?$', re.I)
# Names of rooms and grounds that every second place has: alone they do not tell which one is meant.
_ANY_PLACE = {'дом', 'квартира', 'комната', 'двор', 'улица', 'город', 'село', 'тюрьма', 'дорога', 'house', 'flat', 'room', 'street', 'yard', 'city', 'prison'}
_SHOP = re.compile(r'\b(?:магазин\w*|супермаркет\w*|лавк\w*|shop|store|supermarket)\b', re.I)
_DRAWN_PLACES = (
    (re.compile(r'(?<!\w)(?<!на\s)(?<!за\s)(?<!мимо\s)(?:дома|на\s+(?:\w+\s+)?кухн[ею]|at\s+home|in\s+the\s+kitchen)(?!\w)', re.I), _HOME),
    (re.compile(r'(?<!\w)(?:на\s+улиц[еу]|по\s+улице|down\s+the\s+street|in\s+the\s+street)(?!\w)', re.I), _STREET),
    (re.compile(r'(?<!\w)(?:в\s+(?:магазине|супермаркете|лавке)|in\s+the\s+(?:shop|store|supermarket))(?!\w)', re.I), _SHOP))
# Things that stand only in a shop. A shelf is also at home, so it decides nothing but an unknown place.
_TILL = re.compile(r'(?<!\w)(?:у\s+кассы|за\s+прилавком|к\s+терминалу|на\s+ленте|над\s+сканером|ценник\w*|at\s+the\s+(?:till|checkout)|price\s+tag)(?!\w)', re.I)
_SHELF = re.compile(r'(?<!\w)(?:касс\w*|полк[аиуе]|скан\w+|товар\w*|покупк\w*|shelf|shelves|cashier|goods)(?!\w)', re.I)
_AFAR = re.compile(r'вспомин|вспомни|(?<!\w)дума|мечта|представля|вообра|рассказ(?!ыва|ал|ать)|разговор|истори|фото|картин|(?<!\w)окн|remember|think|imagin|photo|picture|window|story', re.I)


def _town(story, name):
    place = next((l for l in story.places if l['name'] == name), None)
    return bool(place and _TOWN.match(_line(place.get('description')) or name))


def _prison(place):
    return bool(_PRISON.search(place['name']) or _PRISON.match(_line(place.get('description'))))


def _cell(story, n, marks, state):
    """Which prison "in the cell" means: the only one, or the one this person was in most recently or will be next."""
    prisons = {i for i, l in enumerate(story.places, 1) if _prison(l)}
    here = next((l for l in story.places if l['name'] == _place(story, n, marks)), None)
    if not prisons or here and (_prison(here) or _PRISON.search(_line(here.get('description')))):
        return None
    if len(prisons) == 1:
        return min(prisons)
    names = {l['name']: i for i, l in enumerate(story.places, 1)}
    hero = _hero(story, n)
    near = [(abs(i - n), names[place]) for i in state if (place := _place(story, i, state[i][1])) and names.get(place) in prisons
            and (hero is None or hero in state[i][0])]
    return min(near)[1] if near else None


def _named_place(story, action, here):
    """Places called by their name: "in the hall of the Academy", "the rooms of the mansion on Mill Street"."""
    from ..named_event_coverage import _morph
    morph = _morph()
    words = list(re.finditer(r'\w+', action))
    known, own = [lemmas(w[0]) for w in words], lemmas(here)
    noun = lambda word, case: bool(morph and any(p.tag.POS == 'NOUN' and case in p.tag for p in morph.parse(word)[:3]))
    heads, found = {}, set()
    for i, l in enumerate(story.places, 1):
        head = next((w for w in re.findall(r'\w+', l['name']) if noun(w, 'nomn')), '')
        for w in lemmas(head) if head else ():
            heads.setdefault(w, set()).add(i)
    for i, l in enumerate(story.places, 1):
        name = lemmas(l['name'])
        if len(name) < 2 or name <= own:
            continue
        for k in range(len(words)):
            # "A letter from the prison" shows a letter, not the prison.
            if known[k] & name and name <= set().union(*known[k:k + len(name) + 1]) and not _FROM_PLACE.search(action[:words[k].start()]):
                found.add(i)
    for m in re.finditer(r'(?<!\w)(?:в|во|на)\s+(\w+)(?:\s+(\w+))?', action, re.I):
        for word in ([m[1]] if noun(m[1], 'loct') else []) + ([m[2]] if m[2] and (noun(m[1], 'loct') and noun(m[2], 'gent') or not noun(m[1], 'accs') and noun(m[2], 'loct')) else []):
            for w in lemmas(word) - _ANY_PLACE - own:
                found |= heads[w] if len(heads.get(w, ())) == 1 else set()
    return found


def _drawn_place(story, n, marks, action):
    """The number of another place that the line for the artist names, when it is certain."""
    if not action or not story.places or _AFAR.search(action):
        return None
    here = _place(story, n, marks) or ''
    town = _town(story, here)
    found = {i for words, place in _DRAWN_PLACES if words.search(action) and not place.search(here) and not (town and place is not _SHOP)
             for i, l in enumerate(story.places, 1) if place.search(l['name'])}
    if _TILL.search(action) and (not here or _HOME.search(here) or _STREET.search(here)) or not here and 'p' not in marks and _SHELF.search(action):
        found |= {i for i, l in enumerate(story.places, 1) if _SHOP.search(l['name'])}
    from ..named_event_coverage import _morph
    if morph := _morph():
        for m in re.finditer(r'(?<!\w)(?:в|во|на)\s+(?=((?:\w+\s+){0,2}\w+))', action, re.I):
            words = re.findall(r'\w+', m[1])
            for i, l in enumerate(story.places, 1):
                size = len(re.findall(r'\w+', l['name']))
                name = lemmas(l['name'])
                if name and size <= len(words) and lemmas(' '.join(words[:size])) == name and any('loct' in p.tag for p in morph.parse(words[size - 1])) \
                        and not name <= lemmas(here):
                    found.add(i)
    found |= _named_place(story, action, here)
    return found.pop() if len(found) == 1 else None


def _usually_elsewhere(story, n, marks, action):
    here = _place(story, n, marks) or ''
    text = story.text(n) + ' ' + action
    return not _town(story, here) and any(words.search(text) and not place.search(here) and any(place.search(l['name']) for l in story.places)
               for words, place in _USUAL_PLACES)


def _place(story, n, marks):
    chosen = MARKS.fullmatch(marks)[1]
    if chosen == '0':
        return None
    return story.places[int(chosen) - 1]['name'] if chosen else None if 'p' in marks else story.episode(n).get('location')


def _elsewhere(story, n, marks):
    """The text itself names another place of the list ("at home, ...")."""
    context = (story.frames[n - 1].get('storyboard_frame') or {}).get('visual_source_context') or {}
    if context.get('place_source') != 'explicit' or not context.get('place'):
        return False
    return context['place'][0] != _place(story, n, marks)


def _marks(others, past, place):
    return ('+' if others else '') + ('p' if past else '') + (f'@{place}' if place else '')


def _hero(story, n):
    """The person a scene is about, when that is certain."""
    cast = [p for p in story.episode(n).get('characters') or [] if p in story.numbers]
    heroes = [p for p in cast if story.characters[story.numbers[p] - 1].get('role') == 'protagonist']
    return story.numbers[(heroes or cast)[0]] if len(heroes) == 1 or len(cast) == 1 else None


def _judge(story, n, old, new, action):
    """The part of a correction that the text of the frame supports."""
    text = story.text(n) + ' ' + action
    place = _place(story, n, new[1])
    moved = place != _place(story, n, old[1])
    if moved:
        near = [i for i in (n - 1, n, n + 1) if 1 <= i <= len(story.frames) and story.scene(i) == story.scene(n)]
        told_here = [(story.frames[i - 1].get('storyboard_frame') or {}).get('visual_source_context') or {} for i in near]
        moved = bool(place and (place == story.episode(n).get('location')
            or any(c.get('place_source') == 'explicit' and (c.get('place') or [''])[0] == place for c in told_here)
            or any(name.search(place) and any(words.search(t) for t in [text, *map(story.text, near)]) for words, name in _USUAL_PLACES)))
    source = new if moved else old
    # "The past" is easily overused: the editor may only take the mark away.
    past = 'p' in old[1] and 'p' in new[1]
    named = acting(story.text(n), story.characters)
    scene = set(story.episode(n).get('characters') or [])
    name = lambda i: story.characters[i - 1]['name']
    from ..entity_identity import mentions
    told = {story.characters[i]['name'] for i, _, _ in mentions(story.text(n), story.characters, [])}
    hero = _hero(story, n)
    seen = [i for i in new[0] if i in old[0] or name(i) in scene | told]
    seen += [i for i in old[0] if i not in seen and (name(i) in named or i == hero and (not seen or _PERSON.search(story.text(n))))]
    chosen = MARKS.fullmatch(source[1])[1]
    if 'p' in source[1] and not past and not chosen:        # the unknown place belonged to the past
        chosen = None
    return tuple(seen), _marks('+' in old[1] or '+' in new[1], past, chosen)


def _near_hero(story, state, run, hero):
    """The frames of an empty run that are still about the hero of the scene.

    A long scene passes from one person to another. The main hero of the story holds it as long as he was seen or named
    not long ago. Anybody else is there only right after his own frame or just before he comes in.
    """
    from ..entity_identity import mentions
    name = story.characters[hero - 1]['name']
    scene = [n for n in state if story.scene(n) == story.scene(run[0])]
    told = lambda n: hero in state[n][0] or name in (story.frames[n - 1].get('characters') or []) or any(i + 1 == hero for i, _, _ in mentions(story.text(n), story.characters, []))
    his = [n for n in scene if told(n)]
    if not his or story.characters[hero - 1].get('role') == 'protagonist':
        return [n for n in run if n - max((h for h in his if h <= n), default=scene[0]) <= STALE]
    before, after = run[0] - 1, run[-1] + 1
    died = any(_FATE.search(story.text(n)) for n in his if run[0] - STALE <= n <= before)
    follows = before in his and hero in state[before][0] and not died
    last = before if follows else None
    found = []
    for n in run:
        last = n if n in his else last
        if last is not None and n - last <= STALE or after in his and after - n <= GAP:
            found.append(n)
    return found


def _restore_heroes(story, state):
    """Nobody is seen, yet the scene tells about its hero: the hero is there."""
    run = []
    def close():
        hero = _hero(story, run[0]) if run else None
        near = _near_hero(story, state, run, hero) if hero else ()
        if any(_PERSON.search(story.text(n)) or story.characters[hero - 1]['name'] in (story.frames[n - 1].get('characters') or []) for n in near):
            for n in near:
                state[n] = ((hero,), state[n][1])
    for n in sorted(state):
        if run and (n != run[-1] + 1 or story.starts(n) or state[n][0]):
            close()
            run = []
        if not state[n][0]:
            run.append(n)
    close()


def _held_by_actions(story, state, rows, actions):
    """The action names a person the list forgot: whoever acts in the picture is in the picture."""
    for n, action in actions.items():
        if n not in state:
            continue
        seen, marks = state[n]
        added = tuple(i for i in sorted(story.numbers[name] for name in visible(action, story.characters)) if i not in seen and not story.group(i))
        if added:
            state[n] = seen + added, marks
            rows.setdefault(n, state[n])


def _steady(story, state):
    """A person who leaves for a frame or two and is back in the same place never left."""
    for a in sorted(state):
        for i in state[a][0]:
            for b in range(a + 2, a + GAP + 2):
                if b not in state or any(k not in state or story.starts(k) and k > a or 'p' in state[k][1]
                                         or _place(story, k, state[k][1]) != _place(story, a, state[a][1]) for k in range(a, b + 1)):
                    break
                if i in state[b][0]:
                    for k in range(a + 1, b):
                        if i not in state[k][0]:
                            state[k] = tuple(sorted({*state[k][0], i}, key=lambda p: (*state[a][0], *state[k][0], p).index(p))), state[k][1]
                    break


def _shown_things(text, things):
    here = lemmas(text) if things else ()
    found = [(name, look) for name, look in things.items() if lemmas(name) <= here]
    return dict(sorted(found, key=lambda row: not row[1].startswith(SIGN))[:2])


def _signs(things, rows):
    """The words that only name an emblem replace the things the model took them for."""
    signs = {name: SIGN + look for name, look in _things([rows]).items()}
    words = [lemmas(name) for name in signs]
    return {**signs, **{name: look for name, look in things.items() if not any(w <= lemmas(name) for w in words)}}


_ANYWHERE = re.compile(r'^(?:вся\s+история|история|корпорация|вступление|рассказчик|зрител\w+|главное\s+место(?:\s+истории)?)\s*(?:,\s*|$)', re.I)
_BEGINS = re.compile(r'(?<!\w)(?:начн[её]м|начн[её]тся|начина(?:ется|ем|лась|лось)|let\s+us\s+begin|begins?)(?!\w)', re.I)


def _astray(story, state, rows, lines, opening):
    """{frame: its own place and time} without the frames that do belong where they stand."""
    found = {}
    for n, told in rows:
        here = lemmas(_place(story, n, state[n][1]) or '')
        told = _ANYWHERE.sub('', told).strip()
        if told and not here & (lemmas(story.text(n) + ' ' + lines.get(n, '')) | lemmas(told.split(',')[0])) and not (opening and n == opening[-1] and _BEGINS.search(story.text(n))):
            found[n] = told
    return found


_DIED = r'(?:умер(?:ла)?|погиб(?:ла)?|скончал(?:ся|ась)|м[её]ртва?|убита?|застрелена?|казн[её]на?|died|(?:is|was|lies)\s+dead|was\s+(?:killed|shot|murdered))'
_DIED_AFTER = re.compile(rf'^\W*(?:\w+\W+){{0,3}}?{_DIED}(?!\w)', re.I)
_DIED_BEFORE = re.compile(rf'(?<!\w){_DIED}\W+(?:\w+\W+){{0,2}}?$', re.I)
_NOT_DEAD = re.compile(r'(?<!\w)(?:не|ни|если|бы|будто|словно|едва|чуть|почти|якобы|думал\w*|считал\w*|версия|when|if|not|never|almost|nearly|thought)(?!\w)', re.I)
_BODY = re.compile(r'(?<!\w)(?:тел[оауе]\w{0,2}|труп\w*|м[её]ртв\w*|погибш\w*|умерш\w*|портрет\w*|фотограф\w*|снимок|снимк\w+|статуя|могил\w*|надгроб\w*|гроб\w*|призрак\w*|body|corpse|dead|portrait|photo\w*|grave\w*|ghost)(?!\w)', re.I)


# "Не умер, но и человеком быть перестал": from here on there is a creature, and the registry has it as somebody else.
_TURNED = re.compile(r'(?:человеком\s+(?:быть\s+)?перестал|перестала?\s+быть\s+человеком|превратил(?:ся|ась)\s+в\s+(?:\w+\s+)?(?:чудовищ|монстр|существ|твар|зомби|мутант)|'
                     r'(?:turned|transformed)\s+into\s+(?:a|the)\s+(?:\w+\s+)?(?:monster|creature|zombie|mutant)|(?:was|were)\s+no\s+longer\s+human)', re.I)


def _became(story, person):
    """The registry has a creature that used to be this person."""
    mine = lemmas(story.characters[person - 1]['name'])
    return any(i != person and re.search(r'(?<!\w)(?:бывш|former|превращ[её]нн|turned)', c.get('description') or '', re.I)
               and len(mine & lemmas(c.get('description') or '')) >= min(2, len(mine)) for i, c in enumerate(story.characters, 1))


_BESIDE = re.compile(r'(?<!\w)(?:рядом|вместе|бок\s+о\s+бок|наедине)\s+со?\s+$|(?<!\w)(?:beside|next\s+to|together\s+with)\s+$', re.I)
_BURIED = re.compile(r'(?<!\w)(?:похорон|хорон|могил|гроб|склеп|усыпальн|buried|grave|tomb)\w*', re.I)


def _dead(story, state, era, lines):
    """{frame: the people who died earlier and are only left over there}. Whoever acts again in the story itself is alive again."""
    from ..entity_identity import mentions
    from ..named_event_coverage import _morph
    morph, gone, dead, creatures = _morph(), {}, {}, set()
    year = lambda n: int(m[0]) if (m := re.search(r'(?<!\d)(?:1\d|20)\d\d(?!\d)', str(era.get(n) or ''))) else None
    for n in sorted(state):
        text, seen = story.text(n), set(state[n][0])
        named = {story.numbers[name] for name in acting(text, story.characters)}
        died = set()
        for index, a, b in mentions(text, story.characters, []):
            clause = max(text.rfind(mark, 0, a) for mark in '.!?;:…') + 1
            end = min((i for mark in '.!?;:…' if (i := text.find(mark, b)) >= 0), default=len(text))
            subject = not morph or any('nomn' in p.tag for p in morph.parse(re.findall(r'\w+', text[a:b])[-1]))
            if subject and (_DIED_AFTER.match(text[b:end]) or _DIED_BEFORE.search(text[clause:a])) and not _NOT_DEAD.search(text[clause:end]):
                died.add(index + 1)
            elif subject and _TURNED.search(text[b:end]) and _became(story, index + 1):
                died.add(index + 1)
                creatures.add(index + 1)
            # The story itself tells of him again, or somebody rides beside him: a flashback in a world without years.
            elif not _BODY.search(text) and (subject or _BESIDE.search(text[:a]) and not _BURIED.search(text)):
                named.add(index + 1)
        for i in named - died - creatures:
            dead.pop(i, None)
        left = {i for i in seen & set(dead) - died if not story.group(i)}
        if left and ('p' not in state[n][1] or left & creatures) and not _BODY.search(lines.get(n, '')) and not (_BODY.search(text) and not (lines.get(n) and named - set(dead))):
            left = {i for i in left if not _face_of(story, i, lines.get(n, ''))}
            left = {i for i in left if not (year(n) and year(dead[i]) and year(n) < year(dead[i]))}
            if left:
                gone[n] = left
        for i in died:
            dead.setdefault(i, n)
    return gone


def _face_of(story, person, line):
    from ..entity_identity import mentions
    return any(index + 1 == person and _PART.search(line[:a]) for index, a, _ in mentions(line, story.characters, []))


_TWINS = re.compile(r'(?<!\w)(?:близнец\w*|двойняш\w*|twins?)(?!\w)', re.I)
_CHILD_AGE = re.compile(r'(?<!\w)(?:девочк|мальчик|реб[её]н|подрост|\w*летн|\w+\s+лет(?!\w))', re.I)


def _twins(story):
    """The two people the registry calls each other's twin."""
    known = [i for i, c in enumerate(story.characters, 1) if not story.group(i) and _TWINS.search(c.get('description') or '')]
    for one in known:
        for two in known:
            beside = lambda a, b: any(lemmas(story.characters[a - 1]['name'].split()[0]) & lemmas(' '.join(re.findall(r'\w+', about[m.end():])[:2]))
                                      for about in [story.characters[b - 1]['description']] for m in _TWINS.finditer(about))
            if one < two and (beside(one, two) or beside(two, one)):
                return one, two
    return ()


def _same_age(story, state, looks, twins, era):
    """Twins grow up together: beside a child of ten her brother is not a man, whatever his portrait shows."""
    if not twins:
        return
    about = {i: story.characters[i - 1].get('description') or '' for i in twins}
    grown = lambda i: bool(re.match(r'\W*(?:молод\w+\s+|взросл\w+\s+)?(?:мужчина|женщина|man|woman)', about[i], re.I))
    year = lambda text: int(m[0]) if (m := re.search(r'(?<!\d)(?:1\d|20)\d\d(?!\d)', text)) else None
    born = next(filter(None, (year(text) for text in about.values() if re.search('родил|born', text, re.I))), None)
    for n in state:
        now = year(str(era.get(n) or ''))
        if not set(twins) <= set(state[n][0]) or born and now and now - born > 17:
            continue
        for one, two in (twins, twins[::-1]):
            look, other = (looks.get(n) or {}).get(one, ''), (looks.get(n) or {}).get(two, '')
            if look and not _CHILD_AGE.search(look) or other and not re.search('новорожд|младен|newborn|baby', other, re.I):
                continue
            age = re.search(r'(\w+)\s+лет(?!\w)', look or ('' if grown(one) else about[one]), re.I)
            if age and (other or grown(two)):
                boy = re.match(r'\W*(?:\w+\s+)?(?:мужчина|мальчик|man|boy)', about[two], re.I)
                looks.setdefault(n, {})[two] = f"{'мальчик' if boy else 'девочка'}, {age[1]} лет"
                break
    # Between two frames where he is ten, he is ten without his sister too.
    for i in twins:
        child = [n for n in sorted(state) if _CHILD_AGE.search((looks.get(n) or {}).get(i, '')) and re.search(r'лет', looks[n][i])]
        for a, b in zip(child, child[1:]):
            for n in range(a + 1, b) if b - a <= GAP else ():
                if n in state and i in state[n][0] and not (looks.get(n) or {}).get(i):
                    looks.setdefault(n, {})[i] = looks[a][i]


_YOUNG = re.compile(r'(?<!\w)(?:молод(?:ой|ая)|юн(?:ый|ая)|новичок|новичк\w+|студентк?а?|young|rookie|student)(?!\w)', re.I)
_OLD = re.compile(r'(?<!\w)(?:стари\w+|стар(?:ый|ая)|пожил\w+|инвалидн\w+|elderly|old\s+(?:wo)?man|wheelchair)(?!\w)', re.I)
MIDDLE_AGED, AGED = 45, 70


def _grown_old(story, state, looks, era):
    """The portrait is of the young man of the beginning; the years of the frames say how old he is by now."""
    years = {n: int(m[1]) for n in state if (m := re.search(r'(?<!\d)((?:1\d|20)\d\d)(?!\d)', str(era.get(n) or '')))}
    for i, person in enumerate(story.characters, 1):
        about = person.get('description') or ''
        mine = [n for n in years if i in state[n][0]]
        girl = re.match(r'\W*(девочк|мальчик|girl|boy)\w*\s+(\d+)\s+(?:лет|years)', about, re.I)
        if story.group(i) or not mine or not (girl or _YOUNG.search(about)):
            continue
        if girl:        # "1960-е" does not say how old a child is
            mine = [n for n in mine if not re.search(r'\d{4}\s*(?:-?\s*[ехx]|s)', str(era[n]))]
        if not mine:
            continue
        # He was young where the narrator calls him so, else where the story first shows him; the opening runs ahead of it.
        shown = [n for n in mine if not (story.frames[n - 1].get('frame_cast') or {}).get('opened')] or mine
        young = [n for n in shown if _YOUNG.search(story.text(n)) and _YOUNG.search(about)]
        start = min(years[n] for n in shown) if girl else years[(young or shown)[0]]
        often = [y for y in {years[n] for n in mine} if sum(years[n] == y for n in mine) >= 3]
        last = max(often or [years[n] for n in mine])
        woman = re.match(r'\W*(?:\w+\s+)?(?:женщин|девоч|девушк|woman|girl)', about, re.I)
        for n in mine:
            age = (int(girl[2]) if girl else 22) + years[n] - start
            look = (looks.get(n) or {}).get(i, '')
            if girl and 20 <= age <= 60 and _CHILD_AGE.search(look) and not re.search(r'женщин|мужчин', look):
                looks[n][i] = f"{'женщина' if woman else 'мужчина'} {age} лет, {look.split(',', 1)[1].strip()}" if ',' in look else f"{'женщина' if woman else 'мужчина'} {age} лет"
            elif not girl and not look and age >= MIDDLE_AGED:
                words = f"{'глубокая старуха' if woman else 'глубокий старик'}, {min(age, 85)} лет, седые волосы, морщины" if age >= AGED else \
                    f"{'женщина' if woman else 'мужчина'} {age} лет, {'седеющая' if woman else 'седеющий'}, морщины"
                if age >= AGED and years[n] >= last and re.search(r'инвалидн\w+\s+кресл|wheelchair', about, re.I):
                    words += ', в инвалидном кресле'
                looks.setdefault(n, {})[i] = words + f', одежда {years[n]} года'


def _same_years(story, state, era):
    """The same people go on, and only the year jumps there and back: it was a remark of the narrator."""
    groups = {}
    for n in sorted(state):
        if len(state[n][0]) > 1:
            groups.setdefault(frozenset(state[n][0]), []).append(n)
    year = lambda n: (re.findall(r'(?<!\d)(?:1\d|20)\d\d(?!\d)', str(era.get(n) or '')) or [''])[0]
    for rows in groups.values():
        k = 1
        while k < len(rows):
            if year(rows[k]) == year(rows[k - 1]) or rows[k] - rows[k - 1] > 10:
                k += 1
                continue
            back = next((j for j in range(k + 1, len(rows)) if year(rows[j]) == year(rows[k - 1])), None)
            if back is None or any(rows[j] - rows[j - 1] > 10 for j in range(k, back + 1)):
                k += 1
                continue
            for n in rows[k:back]:
                era[n] = era.get(rows[k - 1], '')
            k = back
    for n in state:         # one more person among them for a single frame
        near = [i for i in (n - 1, n + 1) if i in state and len(state[i][0]) > 1 and set(state[i][0]) < set(state[n][0])]
        if len(near) == 2 and era.get(near[0]) and era.get(near[0]) == era.get(near[1]):
            era[n] = era[near[0]]


_NUMBERS = {'один': 1, 'два': 2, 'три': 3, 'четыре': 4, 'пять': 5, 'шесть': 6, 'семь': 7, 'восемь': 8, 'девять': 9, 'десять': 10, 'одиннадцать': 11, 'двенадцать': 12, 'тринадцать': 13,
            'четырнадцать': 14, 'пятнадцать': 15, 'шестнадцать': 16, 'семнадцать': 17, 'восемнадцать': 18, 'девятнадцать': 19, 'двадцать': 20, 'тридцать': 30, 'сорок': 40, 'пятьдесят': 50,
            'шестьдесят': 60, 'семьдесят': 70, 'восемьдесят': 80, 'девяносто': 90, 'сто': 100}
_SPAN = r'((?:\d+|(?:' + '|'.join(sorted(_NUMBERS, key=len, reverse=True)) + r'))(?:\s+(?:один|два|три|четыре|пять|шесть|семь|восемь|девять))?)\s+(?:лет|года|год)(?!\w)'
_LATER = re.compile(rf'(?<!\w)(?:через|спустя)\s+(?:почти\s+|целых\s+|примерно\s+)?{_SPAN}|(?<!\w){_SPAN}\s+спустя|'
                    rf'(?<!\w)(?:пролежал|простоял|прождал|пустовал|прошло|минуло|миновало)\w*\s+(?:\w+\s+){{0,2}}?(?:почти\s+|больше\s+|около\s+)?{_SPAN}', re.I)
_NO_LEAP = re.compile(r'(?<!\w)(?:если|бы|каждые|назад|обещал\w*|мечтал\w*|думал\w*|надеял\w+)(?!\w)', re.I)


def _years_on(story, era):
    """"Fifteen years after the disaster": the text tells the leap itself, and one answer about the whole story misses it."""
    from ..named_event_coverage import _morph
    morph = _morph()
    ahead = lambda n: bool(morph) and any('futr' in morph.parse(w)[0].tag for w in re.findall(r'\w+', story.text(n)))
    year = lambda n: int(m[0]) if (m := re.search(r'(?<!\d)(?:1\d|20)\d\d(?!\d)', str(era.get(n) or ''))) else None
    told = dict(era)
    for n in sorted(told):
        found, now = _LATER.search(story.text(n)), year(n)
        if not found or not now or _NO_LEAP.search(story.text(n)) or re.search(r'(?<!\d)(?:1\d|20)\d\d(?!\d)|тысяч', story.text(n)):
            continue
        words = next(g for g in found.groups() if g).casefold().split()
        years = sum(int(w) if w.isdigit() else _NUMBERS[w] for w in words)
        if not 5 <= years <= 300 or n > 1 and told.get(n - 1) != told.get(n) and (year(n - 1) or now) < now:
            continue            # a couple of years change nothing in the picture; or the answer has the leap already
        # "He will tell the truth" is a glance ahead: it lasts while the narrator speaks in the future.
        glance, i = ahead(n), n
        while i in told and told[i] == told[n] and (i == n or not story.starts(i)) and (i == n or not glance or ahead(i)):
            era[i] = re.sub(r'(?<!\d)(?:1\d|20)\d\d(?!\d)', str(now + years), told[i], count=1)
            i += 1


_THREE = re.compile(r'(?<!\w)(?:втро[её]м|трое|три\s+(?:основател|друг|друз|силуэт|товарищ|партн[её]р)\w*|three\s+(?:friends|founders|partners))(?!\w)', re.I)


def _trio(story, state, lines, named):
    """"Трое друзей" are the three the story has already shown together."""
    from collections import Counter
    sets = Counter(frozenset(seen) for seen, _ in state.values() if len(seen) == 3 and not any(map(story.group, seen)))
    if not sets or (best := sets.most_common(2))[0][1] < 5 or len(best) > 1 and best[1][1] * 2 > best[0][1]:
        return
    from ..entity_identity import mentions
    for n in state:
        line = lines.get(n) or ''
        if n not in named and _THREE.search(line) and len(state[n][0]) < 3 and not mentions(line, story.characters, []) and not mentions(story.text(n), story.characters, []):
            state[n] = tuple(sorted(best[0][0])), state[n][1].replace('+', '')


def _surnamed(story, state, lines):
    """"Граф Эшфорд" may be the father or the son; the narrator has just said which."""
    from ..entity_identity import mentions
    for n in state:
        if state[n][0] or n not in lines:
            continue
        told = {i + 1 for i, _, _ in mentions(story.text(n), story.characters, []) if lemmas(story.characters[i]['name'].split()[-1]) & lemmas(lines[n])}
        if len(told) != 1:
            continue
        i = next(iter(told))
        if not story.group(i):
            state[n] = (i,), state[n][1]


def _grown_up(story, state, looks, era):
    """The portrait shows a girl, but the story has gone on for years: the year of the frame and of her birth tell her age."""
    year = lambda text: int(m[1]) if (m := re.search(r'(?<!\d)((?:1\d|20)\d\d)(?!\d)', text)) else None
    for i, person in enumerate(story.characters, 1):
        about = person.get('description') or ''
        child = re.match(r'\W*(?:\w+\s+)?(девочк|мальчик|girl|boy)', about, re.I)
        birth = re.search(r'(?:родил\w*|born)\s+(?:\w+\s+)?((?:1\d|20)\d\d)', about, re.I)
        if not child or not birth or story.group(i):
            continue
        for n in state:
            now = year(str(era.get(n) or ''))
            if i in state[n][0] and now and 18 <= now - int(birth[1]) <= 90 and not (looks.get(n) or {}).get(i):
                looks.setdefault(n, {})[i] = f"{'взрослый мужчина' if child[1].lower() in ('мальчик', 'boy') else 'взрослая женщина'}, {now - int(birth[1])} лет, не ребёнок"




def _tells_of(story, line, people, seen):
    """The line names one of these people, if only by the surname that nobody else in the frame has."""
    words = lambda ids: frozenset().union(*(lemmas(story.characters[i - 1]['name']) for i in ids)) if ids else frozenset()
    return bool((words(people) - words(seen)) & lemmas(line))


def _lands(era, opened):
    """(the country of a frame, all the countries); "pharmacy, USA, 1998" of a moved frame begins with its place, not with a country."""
    countries = {lemmas(str(told).split(',')[0]) for n, told in era.items() if n not in opened} - {frozenset()}
    def country(n):
        parts = [lemmas(part) for part in str(era.get(n) or '').split(',')]
        return next((part for part in parts if part in countries), parts[0])
    return country, countries


def _abroad(story, state, era, opened=()):
    """"The ruins in Africa" are not where a frame of the USA happens: such a frame only kept the place of the one before it."""
    country, countries = _lands(era, opened)
    for n, (seen, marks) in state.items():
        name = lemmas(_place(story, n, marks) or '')
        if any(c <= name for c in countries) and country(n) and not country(n) & name and not any(c <= name & lemmas(story.text(n)) for c in countries):
            state[n] = seen, re.sub(r'@\d+', '', marks) + '@0'


def _still_abroad(story, state, era, lines, opened=()):
    """{frame: the words} whose line still tells of "the ruins" although the story has long been in another country."""
    country, countries = _lands(era, opened)
    far = []
    for name in (lemmas(l['name']) for l in story.places):
        if inside := [c for c in countries if c <= name]:
            far.append((name, _nouns(name - frozenset().union(*inside))))
    found = {}
    for n, line in sorted(lines.items()):
        if n in state and _place(story, n, state[n][1]) is None and country(n):
            if left := {w for name, words in far if not country(n) & name for w in (words & lemmas(line)) - lemmas(story.text(n))}:
                found[n] = left
    return found


def _nouns(words):
    from ..named_event_coverage import _morph
    morph = _morph()
    return frozenset(w for w in words if not morph or morph.parse(w)[0].tag.POS == 'NOUN')


def _leave(line, words):
    """The same line without "in the ruins"."""
    for adjective in ('', r'\w+\s+'):
        line = re.sub(rf'\s*(?<!\w)(?:в|во|на|среди|у|около|возле|из|под)\s+{adjective}(\w+)(?!\w)', lambda m: '' if lemmas(m[1]) & words else m[0], line, flags=re.I)
    return line.strip(' ,')


def _complete(story, state, opened, opening, era, lines):
    """What the model leaves out or takes for another event, told by the story itself: (frames with their time, numbers of their places)."""
    from collections import Counter
    opened, spots = dict(opened), {}
    country = lambda told: str(told).split(',')[0].strip()
    told = Counter(e for n, e in era.items() if n not in opening and n not in opened and e)
    last = max((n for n in opening if n in opened), default=0)
    if told:
        main = Counter()
        for e, count in told.items():
            main[country(e)] += count
        for n in opening:       # the frames between those of the narrator's summary belong to it too
            text = lemmas(story.text(n))
            if n >= last or n in opened or lemmas(_place(story, n, state[n][1]) or '') & (text | lemmas(lines.get(n, ''))):
                continue
            here = next((c for c, _ in main.most_common() if lemmas(c) and lemmas(c) <= text), main.most_common(1)[0][0])
            opened[n] = max((e for e in told if country(e) == here), key=told.get)
    numbers = {l['name']: i for i, l in enumerate(story.places, 1)}
    for n in opened:            # two people of the summary meet where the story brings them together
        seen = {i for i in state[n][0] if not story.group(i)} if n in opening else ()
        if len(seen) < 2:
            continue
        met = Counter((_place(story, i, state[i][1]), era.get(i, '')) for i in state if i not in opened and seen <= set(state[i][0]))
        if met and (best := met.most_common(1)[0])[1] >= 3 and best[1] >= .6 * sum(met.values()) and best[0][0] in numbers:
            spots[n], opened[n] = numbers[best[0][0]], best[0][1]
    return opened, spots


def _busy(story, state, named):
    """Places with strangers around: named by the model, or strangers were seen there more than once."""
    seen = [_place(story, n, marks) for n, (_, marks) in state.items() if '+' in marks and 'p' not in marks]
    return {story.places[i - 1]['name'] for i in named} | {p for p in seen if p and seen.count(p) > 1}


_HOURS = (('night', re.compile(r'(?<!\w)(?:ноч(?:ь|и|ью|ной|ная|ное)|в\s+полночь|at\s+night|midnight)(?!\w)', re.I)),
          ('evening', re.compile(r'(?<!\w)(?:вечер|вечером|к\s+вечеру|на\s+закате|в\s+сумерках|evening|dusk|sunset)(?!\w)', re.I)),
          ('morning', re.compile(r'(?<!\w)(?:утро|утром|на\s+рассвете|morning|dawn)(?!\w)', re.I)),
          ('daytime', re.compile(r'(?<!\w)(?:день|днём|полдень|day(?:time)?|noon)(?!\w)', re.I)))
_OTHER_DAY = re.compile(r'(?<!\w)(?:вчера|завтра|каждый|каждую|кажд\w+|часто|обычно|иногда|особенно|бывает|yesterday|tomorrow|every)(?!\w)', re.I)


def _hours(story):
    """The time of day of every frame. Without it neighbouring frames jump between noon and night."""
    result, now = {}, ''
    for n in range(1, len(story.frames) + 1):
        if story.starts(n):
            known = str(story.episode(n).get('time') or '')
            now = next((name for name, words in _HOURS if words.search(known)), '')
        text = story.text(n)
        if not _OTHER_DAY.search(text):
            # "The day the king died" names a date, not the light, so daytime comes from the scene alone.
            now = next((name for name, words in _HOURS[:3] if words.search(text)), now)
        result[n] = now
    return result


def _named_later(story, state, rows):
    """Frames whose people only the whole story tells: a prologue speaks of "the second one" long before his name."""
    from ..entity_identity import mentions
    changed = set()
    for n, (seen, _) in rows.items():
        if n not in state or set(seen) == set(state[n][0]) or mentions(story.text(n), story.characters, []):
            continue            # a name in the text itself was read in its own part, with the neighbours
        if not seen and re.search(r'(?<!\w)(?:он|она|они|вы|его|её|ему|ей|им|he|she|they|you|his|her)(?!\w)', story.text(n), re.I):
            continue            # somebody is spoken of here, so the frame is not empty
        state[n] = (tuple(seen), state[n][1])
        changed.add(n)
    return changed


# The years pass inside one scene: the baby of the frame before is ten years old here.
_YEARS_PASS = re.compile(r'(?<!\w)(?:[вк]\s+(?:\w+\s+){1,2}лет(?!\w)|спустя|через\s+(?:\w+\s+){0,2}(?:лет|год\w*|десятилети\w+)(?!\w)|'
                         r'(?:вы|под)рос(?:ла|ли|ло|ший|шая|шие)?(?!\w)|повзросле\w+|years?\s+(?:later|passed)|at\s+the\s+age\s+of|grew\s+up)', re.I)


def _hold_looks(story, rows):
    """{frame: {person: look}}: a look holds until the scene ends, the years pass or a new one comes."""
    held = {}
    for n, person, look, *until in sorted(rows, key=lambda row: (row[0], row[1])):      # `until`: for this frame only
        i = n
        while i <= (until[0] if until else len(story.frames)) and (i == n or not story.starts(i) and not _YEARS_PASS.search(story.text(i))):
            held.setdefault(i, {})[person] = look
            i += 1
    return held


def _things(answers):
    """{thing: constant look}: the first description of a thing holds for the whole story."""
    kept = {}
    for rows in answers:
        for row in rows:
            if isinstance(row, (list, tuple)) and len(row) == 2 and all(isinstance(v, str) and v.strip() for v in row):
                name, look = _line(row[0])[:50], _line(row[1])[:80]
                words = lemmas(name)
                if words and len(kept) < 40 and words not in [lemmas(k) for k in kept]:
                    kept[name] = look
    return kept


def lemmas(text):
    from ..named_event_coverage import _morph
    morph = _morph()
    return frozenset(morph.parse(w)[0].normal_form if morph else w for w in re.findall(r'\w{3,}', text.casefold()))


def _settle_places(story, state, rows, answered, actions, unread):
    """No answer came for a frame that is plainly at home or in the street: the text decides."""
    settled = {}
    for n in sorted(state):
        if n in answered or n in settled or n not in unread:     # the editor read it and left it so
            continue
        text = story.text(n) + ' ' + actions.get(n, '')
        here = _place(story, n, state[n][1]) or ''
        found = {i for words, place in _USUAL_PLACES if words.search(text) and not place.search(here) and not _town(story, here)
                 for i, l in enumerate(story.places, 1) if place.search(l['name'])}
        if len(found) != 1:
            continue
        hero, told = _hero(story, n), acting(story.text(n), story.characters)
        seen = tuple(i for i in state[n][0] if i == hero or story.characters[i - 1]['name'] in told) or state[n][0]
        decided = seen, _marks('+' in state[n][1], 'p' in state[n][1], found.pop())
        i = n
        while i in state and (i == n or i not in rows and i not in answered and not story.starts(i)
                              and not any(w.search(story.text(i)) for w, _ in _USUAL_PLACES)):
            state[i] = settled[i] = decided
            i += 1


# "Видят тело Спенсера и Вескера" lays both of them down: one body is one person's.
_THEN = re.compile(r'(?:,|\s+и|,\s*а|;)?\s+(?:затем|после\s+чего|а\s+потом|и\s+потом)(?!\w)|,\s+(?:and\s+)?then(?!\w)', re.I)
_ONE_BODY = re.compile(r'(?<!\w)(тело)\s+([А-ЯЁ]\w+)\s+и\s+([А-ЯЁ]\w+)(?!\w)')


def _clean_actions(actions, story):
    """A repeated or a studio action says less than the text itself."""
    kept, recent = {}, []
    for n in sorted(actions):
        action = _ONE_BODY.sub(r'\3 и \1 \2', actions[n])
        # "Holds the case, then gives it away" is two pictures: the first one is drawn.
        if (then := _THEN.search(action)) and len(action[:then.start()].split()) >= 3:
            action = action[:then.start()]
        key = ' '.join(re.findall(r'\w+', action.casefold()))
        recent = [(i, k) for i, k in recent if n - i <= 8]
        if not _STUDIO.search(action) and key not in [k for _, k in recent]:
            kept[n] = action
        recent.append((n, key))
    return kept


def _weak(actions, numbers):
    """Frames without a line of their own: none came, or it says what a neighbour has just said."""
    result, recent = [], []
    for n in numbers:
        words = lemmas(actions.get(n, ''))
        if not words or any(len(words & w) >= .6 * len(words | w) for w in recent[-4:]):
            result.append(n)
        recent.append(words)
    return result[:WEAK_FRAMES]


def _hold(story, state, rows, answered, actions):
    """A correction holds as any other state, but never against the text of a frame it was not given for."""
    for n, decided in sorted(answered.items()):
        i = n
        while i in state and (i == n or i not in rows and i not in answered and not story.starts(i)):
            if i > n:
                old, action = state[i], actions.get(i, '')
                if any(wrong(story, i, decided[1], *more) and not wrong(story, i, old[1], *more) for wrong, more in ((_elsewhere, ()), (_usually_elsewhere, (action,)))):
                    break
                acts = acting(story.text(i), story.characters)
                back = tuple(p for p in old[0] if p not in decided[0] and story.characters[p - 1]['name'] in acts)
                state[i] = decided[0] + back, decided[1]
            else:
                state[i] = decided
            i += 1


def _agree(story, state, first, actions, fresh, trusted=(), absent=None):
    """One picture, one meaning: the line for the artist, the people and the place must not contradict each other."""
    from ..entity_identity import mentions
    chosen, named = {}, []
    for n in sorted(state):
        for action in filter(None, (fresh.get(n), actions.get(n))):
            seen, marks = state[n]
            here, was, new = _place(story, n, marks), _place(story, n, first[n][1]), action == fresh.get(n)
            drawn = [i for i in sorted(story.numbers[name] for name in visible(action, story.characters)) if not story.group(i)]
            if set(drawn) & (absent or {}).get(n, set()):       # written from the neighbours: he is not in this frame
                continue
            known = {*seen, *first[n][0], *(story.numbers[p] for p in story.episode(n).get('characters') or [] if p in story.numbers)}
            # The narrator has just named him, or it is his own face and body: no slip of the artist.
            known |= {i for i in drawn if i not in known and (_face_of(story, i, action) or any(
                index + 1 == i for k in range(max(1, n - 2 * NEAR), n + 1) for index, _, _ in mentions(story.text(k), story.characters, [])))}
            target, cell = _drawn_place(story, n, marks, action), _CELL.search(action)
            cell = not target and cell and not _AFAR.search(action[:cell.start()]) and _cell(story, n, marks, first) or None
            target = target or cell
            if not target and not known.issuperset(drawn):
                if n not in trusted or not new:
                    continue
                # Asked twice, the artist's line is about somebody else: the narrator speaks of him, so he is the picture.
                state[n] = tuple(drawn), marks
                chosen[n] = action
                break
            if target:
                if not new and story.places[target - 1]['name'] == was:      # the editor has just taken the frame out of there
                    continue
                hero = _hero(story, n)
                # A place that was only unknown gets its name: nobody has moved, everybody stays.
                # In a cell there is nobody but those who are drawn there.
                people = seen if here is None and not cell else tuple(i for i in seen if i in drawn or i == hero) or (() if drawn else seen)
                if here is None and target in _named_place(story, action, ''):
                    named.append(n)
                others = '+' in marks if here is None and not cell else _strangers(action, drawn)
                state[n] = people + tuple(i for i in drawn if i not in people), _marks(others, 'p' in marks, target)
            elif missing := tuple(i for i in drawn if i not in seen):
                if here != was and not new:
                    continue
                state[n] = seen + missing, marks
            chosen[n] = action
            break
    for n in named:         # the frames beside it in the same scene are in the same place, unless they say otherwise
        for step in (-1, 1):
            i = n + step
            while abs(i - n) <= GAP and i in state and story.scene(i) == story.scene(n) and _place(story, i, state[i][1]) is None and 'p' not in state[i][1]:
                state[i] = state[i][0], _marks('+' in state[i][1], False, int(MARKS.fullmatch(state[n][1])[1]))
                i += step
    _close_unknown(story, state)
    _thin(story, state, {**actions, **chosen})
    return chosen


# With these words the line speaks of more people than it names, so nobody of the cast may be taken out.
_COMPANY = re.compile(r'(?<!\w)(?:коллег\w*|товарищ\w*|друз\w+|друг|подруг\w*|спутни\w+|отряд\w*|команд(?:а|ы|е|у|ой)|групп\w+|экипаж\w*|пар(?:а|ы|очка)|семь\w+|супруг\w*|муж\w{0,3}|жен(?:а|ы|е|у|ой)|'
                      r'мать|матер\w+|от(?:ец|ц\w+)|сын\w*|доч\w+|брат\w*|сест\w+|родител\w+|дет(?:и|ей|ям|ьми)|реб[её]н\w+|все|всех|всем|оба|обе|обоих|обеим?|дво(?:е|их)|тро(?:е|их)|четверо|пятеро|шестеро|'
                      r'два|две|три|четыре|пять|шесть|вместе|вдво[её]м|втро[её]м|он|она|они|ему|ей|им|ним|ней|ними|нему|него|не[её]|них)(?!\w)', re.I)
# He may be called so in his own line.
_ANYONE = re.compile(r'(?<!\w)(?:человек\w*|люд(?:и|ей|ям|ьми|ях)|мужчин\w*|женщин\w*|геро(?:й|я|ю|ем|ев|и|иня|ини)|фигур\w*|силуэт\w*|старик\w*|старух\w*|девочк\w*|мальчи\w+|пар(?:ень|н\w+)|девушк\w*|юнош\w*|'
                     r'незнаком\w+|собеседни\w+|существ\w*|чудовищ\w*|монстр\w*|создани\w+|'
                     # A rank belongs to one man, and the registry does not always tell whose it is.
                     r'корол(?:ь|я|ю|ем|ева|еву|евы|евой)|цар(?:ь|я|ю|[её]м|ица|ицу|ицы)|император\w{0,2}|императриц\w*|фараон\w{0,2}|султан\w{0,2}|хан|принц\w{0,4}|наследни\w+|княз(?:ь|я|ю|ем)|княгин\w+|княжн\w+|'
                     r'лорд\w{0,2}|леди|граф(?:а|у|ом|ин\w+)?|герцог\w*|барон\w*|бастард\w{0,2}|карлик\w{0,2}|вожд(?:ь|я|ю|[её]м)|десниц\w+|мейстер\w{0,2}|президент\w{0,2}|мэр\w{0,2}|директор\w{0,2}|шеф\w{0,2}|'
                     r'king|queen|prince|princess|emperor|lord|lady)(?!\w)', re.I)
_BODY_PART = re.compile(r'(?<!\w)(?:рук[аиуе]?|рук(?:ой|ами|ах)|ладон\w+|пал(?:ец|ьц\w+)|лиц(?:о|а|у|ом|е)|глаз\w{0,3}|взгляд\w*|плеч\w+|спин\w+|ног\w{0,3}|голов\w+|кулак\w*|губ\w+|тел(?:о|а|ом)|тень|тени|улыбк\w+|сл[её]з\w+)(?!\w)', re.I)
# Never one of the heroes.
_CROWD = re.compile(r'(?<!\w)(?:горожан\w*|жител\w+|толп\w+|прохож\w+|зараж[её]нн\w+|крестьян\w*|журналист\w*|зевак\w*|беженц\w+|пассажир\w*|посетител\w+|покупател\w+)(?!\w)', re.I)
# "A monument to the mayor", "a letter for him": his name, not himself.
_DEPICTED = re.compile(r'(?<!\w)(?:памятник\w*|стату\w+|бюст\w*|портрет\w*|фото\w*|снимок|снимк\w+|плакат\w*|им(?:я|ени|енем)|фамили\w+|письм\w+|подпис\w+|могил\w*)\s+(?:\w+\s+){0,2}$', re.I)
# The narrator speaks to the viewer about the video itself.
_TO_VIEWER = re.compile(r'(?<!\w)(?:подпи(?:саться|шитесь|шись|сывайтесь)|лайк\w*|спойлер\w*|в\s+комментари(?:ях|и)|комментари(?:й|и)\s+(?:под|ниже)|(?:остав(?:ьте|ляйте|ить)|пиш(?:ите|и)|напишите)\s+(?:\w+\s+){0,3}(?:комментари\w+|мнение|ниже)|'
                        r'останов(?:ите|и)\s+(?:ролик|видео)|(?:поддерж(?:ите|ать|и)|помо(?:гите|чь))\s+(?:\w+\s+){0,3}канал\w*|палец\s+вверх|наж(?:мите|ать|ми)\s+на\s+колокольчик|'
                        r'подели(?:тесь|ться|сь)\s+(?:\w+\s+){0,2}(?:ролик\w*|видео|выпуск\w*|ссылк\w+)|(?:в|до)\s+следующе(?:м|го)\s+(?:выпуск|ролик|видео)\w*|смотрите\s+до\s+конца|'
                        r'subscribe|spoilers?|in\s+the\s+comments|like\s+button|leave\s+a\s+(?:like|comment)|support\s+(?:the|this|our|my)\s+channel)(?!\w)', re.I)
_THIRD = re.compile(r'(?<!\w)(?:он|она|его|её|ему|ей|им|нём|нем|ней|he|she|his|her|him)(?!\w)', re.I)


def _titles(story, person):
    """What else this person may be called: the words for people in his aliases, in his description and right before his name."""
    known = story.__dict__.setdefault('_called', {})
    if person not in known:
        known[person] = _find_titles(story, person)
    return known[person]


def _find_titles(story, person):
    from ..entity_identity import mentions
    from ..named_event_coverage import _morph
    morph, about = _morph(), story.characters[person - 1]
    aliases = ' '.join(str(a) for a in about.get('aliases') or []) if isinstance(about.get('aliases'), list) else ''
    words = re.findall(r'\w{3,}', f"{aliases} {about.get('description') or ''}".casefold())
    if morph:       # "капитан Эйрис вышел": the narrator himself has told who the captain is
        for n in range(1, len(story.frames) + 1):
            for index, a, b in mentions(story.text(n), [about], []):
                before, name = _WORD_BEFORE.search(story.text(n)[:a]), re.match(r'\w+', story.text(n)[a:b])
                if before and name and _same_case(before[1], name[0]):
                    words.append(before[1].casefold())
    return {p.normal_form for w in words for p in morph.parse(w)[:1] if p.tag.POS == 'NOUN' and 'anim' in p.tag and not {'Name', 'Surn', 'Patr'} & p.tag.grammemes} if morph else set()


def _not_yet(story, state, named):
    """{frame: the people who are not there}: one record of a scene puts its people into all of its frames.

    A supporting person whom the narrator first names much later has not come in, and nobody but the main hero
    stands for the narrator who asks to subscribe.
    """
    from ..entity_identity import mentions
    told = {n: [i + 1 for i, _, _ in mentions(story.text(n), story.characters, [])] for n in state}
    first = {}
    for n in sorted(told):
        for i in told[n]:
            first.setdefault(i, n)
    result = {}
    for n in sorted(state):
        text = story.text(n)
        for i in state[n][0]:
            if i in told[n] or story.group(i) or story.characters[i - 1].get('role') == 'protagonist':
                continue
            pitch = _TO_VIEWER.search(text) and not told[n] and not _THIRD.search(text)
            ahead = n not in named and first.get(i, 0) - n > 2 * NEAR and not _titles(story, i) & lemmas(text)
            # "He walked through the snow", and nobody was named before him: a story may open so.
            if ahead and _THIRD.search(text) and not any(k != i for m in range(n - 3 * NEAR, n) for k in told.get(m, ())):
                ahead = False
            if pitch or ahead:
                result.setdefault(n, set()).add(i)
    return result


def _only_drawn(story, state, lines, skip=()):
    """The artist's line is the picture. Whoever only stayed in the list from the scene would take the part of somebody else:
    "the patrolman holds a pistol" beside the chief of police draws the chief with that pistol."""
    from ..entity_identity import mentions, presence_kind
    from ..named_event_coverage import _morph
    if not (morph := _morph()):
        return
    changed = []
    for n in sorted(state):
        seen, marks = state[n]
        line, text = lines.get(n) or '', story.text(n)
        mine = [i for i in seen if not story.group(i)]
        if not mine or n in skip or not re.search('[а-яё]', line, re.I) or _COMPANY.search(line):
            continue
        # "Шеф Айронс": the rank beside a name is his own and hides nobody else.
        bare = line
        for _, a, b in sorted(mentions(line, story.characters, []), key=lambda m: -m[1]):
            bare = re.sub(r'\w+\s+$', '', bare[:a]) + '.' + bare[b:]
        names = frozenset().union(*(lemmas(story.characters[i - 1]['name']) for i in mine))
        bare = re.sub(r'\w+\s+(\w{3,})', lambda m: '.' if lemmas(m[1]) & names else m[0], bare)
        if _ANYONE.search(bare):
            continue
        words = lemmas(line)
        # A surname alone counts too, unless the full name in the line is somebody else's.
        rest = words.difference(*(lemmas(story.characters[k]['name']) for k, _, _ in mentions(line, story.characters, [])))
        called = {i for i in mine if _titles(story, i) & words or lemmas(story.characters[i - 1]['name']) & rest}
        shown = {story.numbers[name] for name in visible(line, story.characters)}
        shown |= {k + 1 for k, a, _ in mentions(line, story.characters, []) if _BESIDE.search(line[:a]) or not _DEPICTED.search(line[:a]) and not _UNSEEN.search(line[:a])}
        acts = {story.numbers[name] for name in acting(text, story.characters)}
        others = False
        if shown & set(seen) or called:
            told = {k + 1 for k, a, b in mentions(text, story.characters, []) if presence_kind(text, a, b) == 'physical'}
            keep = shown | called | acts | told
        else:
            parsed = [(w, morph.parse(w)[0]) for w in re.findall(r'\w{3,}', line)]
            who = [p for w, _ in parsed for p in morph.parse(w) if p.tag.POS == 'NOUN' and 'anim' in p.tag and 'nomn' in p.tag and p.score >= .1]
            # "Патрульный держит пистолет": an adjective to the dictionary, but no noun follows it, so it is a man.
            row = [morph.parse(w)[0] for w in re.findall(r'\w+', line)]
            who += [p for k, p in enumerate(row) if p.tag.POS in ('ADJF', 'PRTF') and 'nomn' in p.tag and (not k or row[k - 1].tag.POS != 'NOUN')
                    and (k + 1 == len(row) or row[k + 1].tag.POS in ('VERB', 'PREP'))]
            people = {p.normal_form for p in who}
            near = frozenset().union(*(lemmas(story.text(k)) for k in range(n - 2, n + 3) if k in state))
            # "The soldiers" beside three of the cast may be these three; "the patrolman" beside the chief is not the chief.
            others = bool(_CROWD.search(line) or people & near and (len(mine) < 2 or not any(p.tag.number == 'plur' for p in who)))
            if not others and (people or shown or _BODY_PART.search(line) or not parsed or parsed[0][1].tag.POS in ('VERB', 'GRND', 'PRTS')
                               or not any(p.tag.POS == 'NOUN' for _, p in parsed)):
                continue
            keep = acts
        kept = tuple(i for i in seen if i in keep or story.group(i))
        if len(kept) < len(seen):
            state[n] = kept, '+' + marks if others and _OTHERS.search(line) and '+' not in marks else marks
            changed.append(n)
    return changed


# They may be anybody of the cast: whoever is left out here would be lost.
_FAMILY = re.compile(r'(?<!\w)(?:семь\w+|мать|матер\w+|от(?:ец|ц\w+)|сын\w*|доч\w+|муж\w{0,3}|жен[аыуе]\w*|дет(?:и|ей|ям|ьми)|родител\w+|брат\w*|сест\w+|тётк\w+|тетк\w+|все|family|mother|father|son|daughter|husband|wife|children|all|everyone)(?!\w)', re.I)
CROWD = 4           # so many named people at once must be earned by the lines around
NEAR = 3            # frames before and after in which a person is still felt to be there


def _thin(story, state, actions):
    """One record for ten frames keeps five people in all of them, though each is told about once.

    In company a person stays for the frames around the ones that name them; two people alone are left as they are.
    """
    told = {}
    for n in state:
        names = visible(actions.get(n, ''), story.characters) | acting(story.text(n), story.characters)
        told[n] = {story.numbers[name] for name in names if name in story.numbers}
    for n in sorted(state):
        seen, marks = state[n]
        if len([i for i in seen if not story.group(i)]) < CROWD or n not in actions:
            continue
        near = set().union(*(told.get(i, set()) for i in range(n - NEAR, n + NEAR + 1) if i in state and story.scene(i) == story.scene(n)))
        if _FAMILY.search(actions[n]):
            continue
        hero = _hero(story, n)
        kept = tuple(i for i in seen if i in near or i == hero or story.group(i))
        if kept and len(kept) < len(seen):
            state[n] = kept, marks


def _close_unknown(story, state):
    """The same company in the same place before and after: in between they went nowhere. One person alone may have."""
    lost = lambda n: n in state and _place(story, n, state[n][1]) is None and 'p' not in state[n][1]
    for a in sorted(state):
        if lost(a) or not lost(a + 1) or len(state[a][0]) < 2:
            continue
        b = a + 1
        while lost(b):
            b += 1
        place = _place(story, a, state[a][1])
        if b - a - 1 <= GAP and b in state and place and place == _place(story, b, state[b][1]) \
                and not any(story.starts(k) for k in range(a + 1, b + 1)) and all(set(state[k][0]) == set(state[a][0]) for k in range(a + 1, b + 1)):
            number = next((i for i, l in enumerate(story.places, 1) if l['name'] == place), None)
            for k in range(a + 1, b) if number else ():
                state[k] = state[k][0], _marks('+' in state[k][1], False, number)


def _doubts(state, rows, story, actions):
    """Frames where the answer and the text disagree; the code only asks, it does not decide."""
    result, silent = [], 0
    for n in sorted(state):
        seen, marks = state[n]
        text = story.text(n)
        names = {story.characters[i - 1]['name'] for i in seen}
        acts = acting(text, story.characters)
        if n in rows or names & acts or names & set(story.frames[n - 1].get('characters') or []):
            silent = 0
        else:
            silent += 1
        # The analyzer placed people in this scene, the answer shows nobody at its start.
        emptied = story.starts(n) and not seen and '+' not in marks and set(story.episode(n).get('characters') or []) & set(story.numbers)
        if acts - names or emptied or _elsewhere(story, n, marks) or _usually_elsewhere(story, n, marks, actions.get(n, '')) or _drawn_place(story, n, marks, actions.get(n, '')) or (story.starts(n) and n not in rows) or (names and silent == STALE):
            result.append(n)
    return result


def _ready(story, previous):
    """What an earlier run has decided and the project keeps, in the form this step works with."""
    places = {l['name']: i for i, l in enumerate(story.places, 1)}
    state, actions, looks, eras = {}, {}, [], []
    for n, scene in enumerate(story.frames, 1):
        cast = scene.get('frame_cast') or {}
        place = places.get(scene.get('location'))
        marks = _marks(cast.get('others'), cast.get('when') == 'past', place or 0)
        state[n] = tuple(story.numbers[p] for p in scene.get('characters') or [] if p in story.numbers), marks if place else marks + '@0'
        if cast.get('show'):
            actions[n] = cast['show']
        for person, look in ((story.numbers[p], look) for p, look in (cast.get('looks') or {}).items() if p in story.numbers):
            if held := next((row for row in looks if row[1:] == [person, look, n - 1]), None):
                held[3] = n
            else:
                looks.append([n, person, look, n])
        if cast.get('era') and (not eras or eras[-1][1] != cast['era']):
            eras.append([n, cast['era']])
    things = [[name, look] for name, look in (previous.get('things') or {}).items()]
    return state, actions, looks, eras, {1: things}, {places[p] for p in previous.get('busy') or [] if p in places}


def output_tokens(frames, per_frame):
    return frames * per_frame + 80


def worst_price(prompt, text, tokens_out, now=None):
    price = ((len(prompt) + len(text)) / CHARS_PER_TOKEN + 50) * PRICE['in_miss'] + tokens_out * PRICE['out']
    return price * (2 if is_peak(now or datetime.now(timezone.utc)) else 1)


def _eras(story, rows):
    """{frame: country and time}: each holds until the next one; the first also covers what is before it."""
    rows = sorted(rows)
    if not rows:
        return {}
    result, now = {}, rows[0][1]
    for n in range(1, len(story.frames) + 1):
        while rows and rows[0][0] <= n:
            now = rows.pop(0)[1]
        result[n] = now
    return result


def _turns(era):
    """How many times the country or the years change."""
    told = [era[n] for n in sorted(era)]
    return sum(a != b for a, b in zip(told, told[1:]))


def _apply(story, n, decided, action, check, things=None, busy=(), looks=None, era='', hour='', absent=()):
    seen, marks = decided
    scene = story.frames[n - 1]
    others = '+' in marks or _strangers(story.text(n) + ' ' + action, seen)
    people = [story.characters[i - 1] for i in seen]
    names = [c['name'] for c in people]
    ids = [c.get('cast_id') or c['id'] for c in people]
    # Whoever the text names and nobody sees is only talked about.
    from ..entity_identity import mentions
    about = [story.characters[i]['name'] for i, _, _ in mentions(story.text(n), story.characters, [])]
    about = [m for m in dict.fromkeys([*about, *(scene.get('characters') or []), *(scene.get('mentioned_characters') or [])]) if m not in names]
    scene.update(
        characters=names, character_ids=ids, cast=[{'character_id': i, 'name': m} for i, m in zip(ids, names)],
        mentioned_characters=about, depicted_people=[],
        offscreen_characters=[], voice_only_characters=[], episodic_people=[], background_roles=[],
        visible_people=len(names), raw_visible_people=len(names), population_count_basis='frame_cast',
        # "Nobody" next to a text about a person is a miss, not an empty room.
        population_policy='source_group' if others else 'source_reviewed_participants' if names
            else 'source_unspecified' if action or _PERSON.search(story.text(n)) else 'object_only',
        wardrobe={m: (scene.get('wardrobe') or {}).get(m, 'default') for m in names},
        frame_cast={'version': VERSION, 'when': 'past' if 'p' in marks else 'now', 'others': others,
                    'show': action, 'check': check,
                    # Strangers far behind: a shop is not empty in one frame and full in the next.
                    'around': not others and _place(story, n, marks) in busy,
                    'things': _shown_things(action or story.text(n), things or {}),
                    # A child, a wound, other clothes: the portrait keeps the face, not this moment.
                    'looks': {story.characters[i - 1]['name']: look for i, look in (looks or {}).items() if i in seen and look},
                    'era': era})
    if absent:      # nobody may put them back on the way to the artist
        scene['frame_cast']['absent'] = sorted(story.characters[i - 1]['name'] for i in absent if i not in seen)
    scene['time'] = hour or scene.get('time') or ''
    # The code guesses a place by words too. The model has just decided it.
    # A queue or an army is a group to draw, not one person with a portrait.
    from ..subject_policy import normalize_scene
    # A group of the registry left from an earlier answer is not here any more unless it is named again.
    registry = {c['name'] for c in story.characters}
    for key in ('source_subjects', 'source_animals', 'source_groups'):
        if scene.get(key):
            scene[key] = [v for v in scene[key] if (v.get('name') if isinstance(v, dict) else v) not in registry]
    scene.update(normalize_scene(scene, story.characters))
    name = _place(story, n, marks)
    # A past event in a place outside the list never happens in the narrator's room.
    place = {'name': UNKNOWN_PLACE} if name is None else next((l for l in story.places if l['name'] == name), None)
    if place:
        known = place['name'] != UNKNOWN_PLACE
        scene.update(location=place['name'], location_ref=place['name'] if known else '', location_id=place.get('id'))


def assign(analysis, story_text, *, allowed=True, api_key=None, client=None, cache=None, progress=None, limit=ANALYSIS_LIMIT_USD, known=None, previous=None, offered=None, shared=None):
    """Return `analysis` with the people and the place of the frames decided by the model.

    `known` holds the lines for the artist a finished project already has: deciding it again may improve them, never lose them.
    `previous` is the report of the run that decided the project: if it read the frames well, they are not read and paid for again.
    `offered` holds lines paid for in another project with the same text, for the frames that have none here,
    `shared` its country and years by frame and the people of its prologue.
    """
    if not allowed or not analysis.get('scenes') or not analysis.get('characters'):
        return analysis
    if ((analysis.get('diagnostics') or {}).get('frame_cast') or {}).get('version') == VERSION:
        return analysis
    result = copy.deepcopy(analysis)
    story = _Story(result)
    people = set(range(1, len(story.characters) + 1))
    cache = cache or DiskCache()
    usage = result.setdefault('deepseek_usage', {})
    before = usage.get('cost_usd') or 0
    # What was paid for this step earlier lies in the cache. Counting it twice made the repeated step ask shorter questions.
    planned = before if known is None else min(before, (result.get('diagnostics') or {}).get('cost_usd') or before)
    stats, owned, errors, counts = Stats(), client is None, [], {'cached': 0, 'unpaid': 0, 'sent': 0}
    stopped = False
    time_price = 0      # kept for the one question about the country and the years of a long story
    whole, corrected, retried = False, 0, []

    def stored(prompt, text):
        return cache.read_path(cache.directory / ('frame-cast-' + hashlib.sha256((QUESTIONS + prompt + text).encode()).hexdigest() + '.json')).is_file()

    def ask(prompt, text, numbers, tokens_out, schema=Answer):
        """Rows and actions from the cache or the model; None when it was not or could not be asked."""
        nonlocal client, stopped
        key = hashlib.sha256((QUESTIONS + prompt + text).encode()).hexdigest()
        name = 'frame-cast-' + key
        path = cache.directory / (name + '.json')
        with cache.lock(name):
            cached = cache.read_path(path)
            if cached.is_file():
                try:
                    found = _accept(Answer.model_validate_json(cached.read_text(encoding='utf-8')), set(numbers), people, len(story.places))
                    counts['cached'] += 1
                    return found
                except ValueError:
                    pass
            if stopped:
                return None
            if counts['sent'] >= MAX_REQUESTS or before + stats.cost_usd + worst_price(prompt, text, tokens_out) > limit - (0 if prompt == WHEN else time_price):
                counts['unpaid'] += 0 if prompt in (WHEN, WHO, START) else len(numbers)       # its frames keep the time told by their own part
                return None
            try:
                if client is None:
                    from .client import JsonClient
                    client = JsonClient(api_key=api_key, frame_requests=MAX_REQUESTS)
                counts['sent'] += 1
                answer = client.ask_json([{'role': 'system', 'content': prompt}, {'role': 'user', 'content': text}],
                    schema, stats, phase=f"D{counts['sent']}", script_hash=key, output_tokens=tokens_out)
            except AnalysisError as error:      # the finished breakdown is still worth saving
                errors.append(str(error)[:200])
                # No answer or no money: stop. One spoiled answer only loses its own frames.
                stopped = isinstance(error, ProviderError) or client is None or len(errors) > 6
                return None
            found = _accept(answer, set(numbers), people, len(story.places))
            if found[0] or prompt in (FILL, START) or prompt == WHEN and found[5] or prompt == REVIEW and not answer.f:      # "no errors" is an answer too
                atomic_json(path, {'f': [[n, list(seen), marks] for n, (seen, marks) in found[0].items()],
                                   'a': [[n, action] for n, action in found[1].items()], 'o': found[2], 'b': found[3], 'l': found[4], 'e': found[5]})
            return found

    state, rows, actions, doubtful, unsure, things, busy, looks, eras = {}, {}, {}, [], [], {}, set(), [], []
    named, refused, borrowed, opened, signs, faceless, spots, late, absent = set(), 0, {}, {}, [], {}, {}, {}, {}
    ready = bool(previous) and previous.get('version') in READ_WELL and not previous.get('left') and all(s.get('frame_cast') for s in story.frames)
    try:
        short, wanted, fresh = 0, set(), {}
        if ready:
            state, actions, looks, eras, things, busy = _ready(story, previous)
            wanted, tidy, first, whole = set(state), _clean_actions(actions, story), dict(state), True
        else:
            batches = sorted(story.batches(), key=lambda b: -b[0])
            # Who is seen matters most, then the editor, then the actions: those get the money that is left.
            changes = [worst_price(PROMPT + NO_ACTIONS, text, output_tokens(len(numbers), TOKENS_PER_SHORT_FRAME)) for _, numbers, text in batches]
            editor = sum(worst_price(REVIEW, text, output_tokens(len(numbers), TOKENS_PER_REVIEW)) for _, numbers, text in batches)
            # A frame nobody described falls back to the bare narration, so in a long story the lines come before the editor.
            tight = planned + editor + sum(worst_price(PROMPT + ACTIONS, text, output_tokens(len(numbers), TOKENS_PER_FRAME) + TOKENS_FOR_THINGS) for _, numbers, text in batches) > limit
            if tight:
                editor = min(editor, LATER_USD)
            if len(story.frames) > ONE_TIME_FRAMES:
                time_price = worst_price(WHEN, story.outline({}), 300 + 18 * sum(map(story.starts, range(1, len(story.frames) + 1))))
                # Who is seen comes first: without money for both, every part tells its own country.
                time_price = time_price if planned + sum(changes) + time_price < limit else 0
                editor += time_price
            if planned + sum(changes) + editor < limit:      # enough for every frame: read the story in its own order
                batches.sort(key=lambda b: b[1][0])
            queue = [(numbers, text, TOKENS_PER_FRAME, price) for (_, numbers, text), price in zip(batches, changes)]
            while queue:
                numbers, text, per_frame, _ = queue.pop(0)
                if last := state.get(numbers[0] - 1):       # what holds from the part read before
                    here = _place(story, numbers[0] - 1, last[1])
                    text = text.replace('Кадры:\n', f"К этому моменту видны: {','.join(map(str, last[0])) or 'никто'}; место: {_line(here) or 'другое'}\nКадры:\n", 1)
                tokens = output_tokens(len(numbers), per_frame) + TOKENS_FOR_THINGS
                brief = not stored(PROMPT + ACTIONS, text) and planned + stats.cost_usd + worst_price(PROMPT + ACTIONS, text, tokens) + sum(q[3] for q in queue) + editor > limit
                short += len(numbers) if brief else 0
                wanted |= set() if brief else set(numbers)
                broken = len(errors)
                if progress:
                    progress(f'Кто виден в кадрах {numbers[0]}–{numbers[-1]}', 70)
                found = ask(PROMPT + (NO_ACTIONS if brief else ACTIONS), text, numbers, output_tokens(len(numbers), TOKENS_PER_SHORT_FRAME) if brief else tokens)
                if not found and known is not None and not brief and not stopped and len(errors) == broken:     # no money for the long question
                    found = ask(PROMPT + NO_ACTIONS, text, numbers, output_tokens(len(numbers), TOKENS_PER_SHORT_FRAME))
                if found:
                    rows |= found[0]
                    actions |= found[1]
                    things[numbers[0]] = found[2]
                    busy |= set(found[3])
                    looks += found[4]
                    eras += found[5]
                    _spread(found[0], numbers, story, state)
                elif len(errors) > broken and not stopped and len(numbers) > (1 if per_frame == TOKENS_PER_FRAME else SMALLEST_PART):
                    # Cut off or spoiled: sixty frames must not stay undecided because of one answer.
                    middle = len(numbers) // 2
                    queue[:0] = [(part, story.part(part), TOKENS_PER_RETRY, 0) for part in (numbers[:middle], numbers[middle:])]
                    retried.append(errors.pop())
            for n, action in (known or {}).items():
                if n in state and action:
                    actions.setdefault(n, action)
            _held_by_actions(story, state, rows, actions)
            doubtful = _doubts(state, rows, story, actions)
            answered = {}
            # The editor reads everything if the money allows; otherwise only the contradictions.
            parts = [numbers for numbers in sorted(numbers for _, numbers, _ in batches) if any(n in state for n in numbers)]
            tidy = _clean_actions(actions, story)
            weak = {n for numbers in parts if any(n in actions for n in numbers) for n in _weak(tidy, numbers)}
            # With the lines for the artist when the money allows, without them otherwise.
            owed = 0
            if tight:
                owed = LATER_USD + sum(worst_price(FILL, story.registry + 'x' * 200 * FILL_FRAMES, output_tokens(FILL_FRAMES, TOKENS_PER_LINE)) for _ in range(0, sum(n not in tidy for n in state), FILL_FRAMES))
                wanted = set(state)     # what was read without lines gets them from what is left
            for shown, per_frame in ((tidy, TOKENS_PER_REWRITE), ({}, TOKENS_PER_REVIEW)):
                texts = [story.review(numbers, state, set(doubtful), shown, weak if shown else ()) for numbers in parts]
                whole = before + stats.cost_usd + owed + sum(worst_price(REVIEW, text, output_tokens(len(numbers), per_frame))
                                                      for numbers, text in zip(parts, texts)) <= limit
                if whole:
                    break
            lost, unread = [], set() if whole else set(state)
            for numbers, text in zip(parts, texts) if whole else ():
                if progress:
                    progress(f'Проверяю раскадровку: кадры {numbers[0]}–{numbers[-1]}', 72)
                found = ask(REVIEW, text, numbers, output_tokens(len(numbers), per_frame))
                fresh |= found[1] if found and shown else {}
                for n, row in (found[0] if found else {}).items():
                    if n in state:
                        answered[n] = _judge(story, n, state[n], row, actions.get(n, ''))
                if not found:       # the answer was lost: ask at least about the doubtful frames
                    lost += [n for n in doubtful if n in numbers]
                    unread |= set(numbers)
            asked = lost if whole else doubtful
            for start in range(0, min(len(asked), CHECK_FRAMES * CHECK_REQUESTS), CHECK_FRAMES):
                part = asked[start:start + CHECK_FRAMES]
                if progress:
                    progress(f'Перепроверяю спорные кадры: {len(part)}', 72)
                found = ask(CHECK, story.question(part, state), part, output_tokens(len(part), TOKENS_PER_CHECK))
                answered |= found[0] if found else {}
            first = dict(state)
            _hold(story, state, rows, answered, actions)
            _settle_places(story, state, rows, answered, actions, unread)
            _restore_heroes(story, state)
            _steady(story, state)
        if len(story.frames) > ONE_TIME_FRAMES:
            numbers = list(range(1, len(story.frames) + 1))
            if progress:
                progress('Сверяю людей, страну и время со всей историей', 73)
            starts = sum(map(story.starts, numbers))
            if not (ready and previous['version'] in TIME_KNOWN) and (found := ask(WHEN, story.outline(state), numbers, 300 + 18 * starts, WholeStory)):
                eras = found[5] or eras
            time_price = 0
            # The same story told more finely elsewhere, already paid for.
            theirs = (shared or {}).get('eras') or {}
            if len(theirs) > .8 * len(numbers) and _turns(theirs) > _turns(_eras(story, eras)):
                eras = [[n, theirs[n]] for n in sorted(theirs)]
            nameless = set(story.nameless())
            told = {n: row for n, row in ((shared or {}).get('prologue') or {}).items() if n in nameless}
            found = ({n: ([story.numbers[p] for p in people if p in story.numbers], '') for n, (people, _) in told.items()},
                     [[n, story.numbers[p], look] for n, (_, worn) in told.items() for p, look in worn.items() if p in story.numbers]) if told else None
            known = ready and previous['version'] in PROLOGUE_KNOWN
            if not found and nameless and not known and (answer := ask(WHO, story.fates(state, nameless), sorted(nameless), 120 + 14 * len(nameless), WholeStory)):
                found = answer[0], answer[4]
            if found:
                before_names = {n: set(state[n][0]) | {story.numbers[p] for p in story.episode(n).get('characters') or [] if p in story.numbers} for n in state}
                named = _named_later(story, state, found[0])
                absent = {n: out for n in named if (out := {i for i in before_names[n] - set(state[n][0]) if not story.group(i)})}
                for n in named:         # a line about the person who was wrong there would bring him back
                    for lines in (tidy, fresh):
                        if any(story.numbers[name] not in state[n][0] for name in visible(lines.get(n, ''), story.characters) if not story.group(story.numbers[name])):
                            del lines[n]
                looks = [row for row in looks if row[0] not in named] + [row + [row[0]] for row in found[1]]
            # The narrator sums the story up before its first scene: those frames are not in the place of that scene.
            opening = story.opening(state)
            strays = sorted({*(opening if nameless & set(opening) else ()), *story.emblems(state)})
            if ready and previous['version'] in START_KNOWN:
                opened = {n: cast.get('era', '') for n in state if (cast := story.frames[n - 1].get('frame_cast') or {}).get('opened')}
            elif strays and (
                    found := ask(START, story.start(state, strays, _eras(story, eras)), strays, 200 + 24 * len(strays), WholeStory)):
                opened, signs = _astray(story, state, found[5], {**tidy, **fresh}, opening), found[2]
            opened, spots = _complete(story, state, opened, opening, _eras(story, eras), {**tidy, **fresh})
            for n in opened:
                state[n] = state[n][0], re.sub(r'@\d+', '', state[n][1]) + f'@{spots.get(n, 0)}'
            _abroad(story, state, {**_eras(story, eras), **opened}, opened)
            # "The old man under the hand of his creature" was written before anybody knew it was Wesker: write it anew.
            if not (ready and previous['version'] == VERSION):
                era = {**_eras(story, eras), **opened}
                for n, words in _still_abroad(story, state, era, {**tidy, **fresh}, opened).items():
                    for lines in (tidy, fresh):
                        if n in lines:
                            lines[n] = _leave(lines[n], words)
                for n in _still_abroad(story, state, era, {**tidy, **fresh}, opened):
                    faceless[n] = fresh.pop(n, None) or tidy.get(n)
                    tidy.pop(n, None)
                for n in sorted(state):
                    if (n in named or (story.frames[n - 1].get('frame_cast') or {}).get('named')) and state[n][0]:
                        line = fresh.get(n) or tidy.get(n) or ''
                        if line and not set(state[n][0]) <= {story.numbers[p] for p in visible(line, story.characters)}:
                            faceless[n] = line
                            fresh.pop(n, None), tidy.pop(n, None)
        late = _dead(story, state, {**_eras(story, eras), **opened}, {**tidy, **fresh})
        for n, people in late.items():
            state[n] = tuple(i for i in state[n][0] if i not in people), state[n][1]
            for lines in (tidy, fresh):
                if n in lines and _tells_of(story, lines[n], people, state[n][0]):
                    del lines[n]
        for n in state if ready else ():
            if out := {story.numbers[p] for p in (story.frames[n - 1].get('frame_cast') or {}).get('absent') or [] if p in story.numbers}:
                absent[n] = absent.get(n, set()) | out
        for n, people in _not_yet(story, state, named).items():
            absent[n] = absent.get(n, set()) | people
        for n, people in absent.items():
            state[n] = tuple(i for i in state[n][0] if i not in people), state[n][1]
            for lines in (tidy, fresh):
                if n in lines and _tells_of(story, lines[n], people, state[n][0]):
                    del lines[n]
        twins = _twins(story)
        for n in sorted(state) if twins else ():
            words = f"{story.text(n)} {fresh.get(n) or tidy.get(n) or ''}"
            if re.search(r'(?<!\w)(?:близнецы|двойняшки|the\s+twins)(?!\w)', words, re.I) and not re.search(r'родил|новорожд|младен|\bborn\b|newborn', words, re.I):
                state[n] = state[n][0] + tuple(i for i in twins if i not in state[n][0] and i not in late.get(n, ())), state[n][1]
        # The narrator tells what one hero did, and the frame shows quite other people: the hero himself is the picture.
        for n in sorted(state):
            told = {story.numbers[p] for p in acting(story.text(n), story.characters)} - set(late.get(n, ()))
            told = {i for i in told if (first_word := re.match(r'\W*(\w+)', story.text(n))) and lemmas(first_word[1]) & lemmas(story.characters[i - 1]['name'])}
            line = fresh.get(n) or tidy.get(n) or ''
            if told and line and state[n][0] and n not in named and not told & set(state[n][0]) and not any(map(story.group, (*told, *state[n][0]))) \
                    and not _tells_of(story, line, told, ()):
                state[n] = tuple(sorted(told)), state[n][1]
                fresh.pop(n, None), tidy.pop(n, None)
        # The other project may have seen somebody else there: only a line about the people and the place of this frame fits.
        fits = lambda n, line: all(i in state[n][0] or story.group(i) for i in (story.numbers[p] for p in visible(line, story.characters))) \
            and not _drawn_place(story, n, state[n][1], line)
        borrowed = {n: line for n, line in (offered or {}).items() if n in state and n not in tidy and n not in fresh and fits(n, line)}
        _surnamed(story, state, {**tidy, **fresh})
        fresh = _clean_actions({**fresh, **borrowed}, story)
        actions = _clean_actions(_agree(story, state, first, tidy, fresh, absent=absent), story)
        # The model skips lines now and then. A frame without one falls back to the bare narration, so ask again.
        for size in (FILL_FRAMES, FILL_AGAIN, FILL_LAST):
            empty = [n for n in sorted(state) if n in wanted and n not in actions]
            for start in range(0, len(empty), size):
                part = empty[start:start + size]
                if progress:
                    progress(f'Дописываю кадры без описания: {len(part)}', 73)
                found = ask(FILL, story.unwritten(part, state, actions, opened, late, absent) + ('\nНапиши строки для кадров: ' if size == FILL_FRAMES else '\nБез строки остались, напиши для каждого: ') + ', '.join(map(str, part)), part, output_tokens(len(part), TOKENS_PER_LINE if size == FILL_FRAMES else TOKENS_PER_LINE_AGAIN))
                fresh |= {n: line for n, line in _clean_actions(found[1], story).items() if not (out := late.get(n, set()) | absent.get(n, set())) or not _tells_of(story, line, out, state[n][0])} if found else {}
            if not empty:
                break
            actions = _clean_actions(_agree(story, state, first, {**tidy, **actions}, fresh, empty if size != FILL_FRAMES else (), absent), story)
            refused = sum(n in fresh and n not in actions for n in empty)
        actions = {**{n: line for n, line in faceless.items() if n not in actions}, **actions}
        # Still nothing: the other project's line with everybody of this frame and somebody else beside them is better than the bare text.
        spare = {n: line for n, line in (offered or {}).items() if n in state and n not in actions and n not in named and not _drawn_place(story, n, state[n][1], line)
                 and set(state[n][0]) <= {story.numbers[p] for p in visible(line, story.characters)}}
        if spare:
            actions = _clean_actions(_agree(story, state, first, actions, spare, spare, absent), story)
        for n in opened:        # a neighbour's line must not bring it back
            state[n] = state[n][0], re.sub(r'@\d+', '', state[n][1]) + f'@{spots.get(n, 0)}'
        _only_drawn(story, state, actions, {*named, *faceless})
        _trio(story, state, actions, named)
        _surnamed(story, state, actions)
        corrected = sum(state[n] != first[n] for n in state)
        for n in doubtful:
            names = {story.characters[i - 1]['name'] for i in state[n][0]}
            if (n not in answered and state[n] == first[n] and (errors or not whole)) or acting(story.text(n), story.characters) - names or _elsewhere(story, n, state[n][1]):
                unsure.append(n)
    finally:
        if owned and client is not None:
            client.close()
    looks, era = _hold_looks(story, looks), {**_eras(story, eras), **opened}
    _same_years(story, state, era)
    _years_on(story, era)
    _same_age(story, state, looks, _twins(story), era)
    _grown_up(story, state, looks, era)
    _grown_old(story, state, looks, era)
    things, busy = _signs(_things(things[k] for k in sorted(things)), signs), _busy(story, state, busy)
    hours = _hours(story)
    for n, decided in state.items():
        before = story.frames[n - 1].get('frame_cast') or {}
        _apply(story, n, decided, actions.get(n, ''), n in unsure, things, busy, looks.get(n), era.get(n, ''), hours[n], absent.get(n, ()))
        for mark, frames in (('named', named), ('opened', opened), ('late', late)):
            if n in frames or ready and before.get(mark):
                story.frames[n - 1]['frame_cast'][mark] = True
    left = len(story.frames) - len(state)
    for name in ('tokens_in', 'tokens_out', 'cost_usd', 'cache_hit_tokens', 'cache_miss_tokens'):
        usage[name] = (usage.get(name) or 0) + getattr(stats, name)
    usage['frame_cast_cost_usd'] = stats.cost_usd
    diagnostics = result.setdefault('diagnostics', {})
    diagnostics['frame_cast'] = {'version': VERSION, 'frames': len(state), 'left': left, 'changes': len(rows), 'actions': len(actions), 'things': things, 'busy': sorted(busy), 'era': list(dict.fromkeys(era.values())), 'looks': len(looks),
                                 'doubtful': len(doubtful), 'reviewed': whole, 'rewritten': len(fresh), 'corrected': corrected, 'named': sorted(named), 'check': unsure, 'over_limit': counts['unpaid'], 'short': bool(short), 'without_actions': len(state) - len(actions), 'refused': refused, 'topped_up': ready, 'borrowed': sum(actions.get(n) == line for n, line in borrowed.items()),
                                 'cached_batches': counts['cached'], 'errors': errors, 'retried': len(retried), 'usage': asdict(stats)}
    notes = []
    if left:
        reason = f' {errors[0]}' if errors else f' Потолок цены разбора: {limit:g} $.' if counts['unpaid'] else ''
        notes.append(f'Кто виден, не уточнено в {left} кадрах: там это определено по словам текста.{reason}')
    if unsure:
        notes.append('Проверьте, кто виден, в кадрах: ' + ', '.join(map(str, unsure[:40])) + (' и других.' if len(unsure) > 40 else '.'))
    if notes:
        diagnostics['warnings'] = [*(diagnostics.get('warnings') or []), *notes]
    return result
