"""AI-planned stock search for any niche.

One bounded DeepSeek pass turns narration fragments into English search ladders
(specific -> related -> setting -> mood). Search, ranking and assignment are local.
Nothing here touches frame generation, Flow or the analyzer budget.
"""
import hashlib
import json
import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger(__name__)

PLAN_VERSION = 'ai-stock/5'
LEVELS = ('specific', 'related', 'setting', 'mood')
WEIGHTS = {'specific': 1.0, 'related': .88, 'setting': .74, 'mood': .6}
ACCEPT = .5           # at least half of the query words must be found in the file's title/tags
ENOUGH = 2            # candidates per fragment after which the ladder stops
PER_FRAGMENT = 6      # one pre-selected frame + up to 5 spares per place
JUDGE_BATCH = 25
BATCH = 30
MAX_BATCHES = 10
BATCH_OUTPUT_TOKENS = 8192
SEARCH_WORKERS = 3
MAX_SEARCHES = 160
_STOP = {'the', 'and', 'with', 'from', 'for', 'over', 'into', 'near', 'of', 'in', 'on', 'at', 'a', 'an', 'to'}

SYSTEM = """Ты помогаешь видеомонтажёру подобрать бесплатные стоковые фото и видео (Pixabay, Wikimedia Commons) под закадровый текст. Тема ролика может быть любой: история, наука, медицина, быт, природа, технологии, финансы и т.д. Определи её по тексту сам.

Дан контекст всей истории (название, места, герои, начало) и для каждого фрагмента соседние фразы before/after. Сначала пойми, о чём ролик и что именно происходит во фрагменте В ЭТОЙ истории (какое место, эпоха, событие), и подбирай образ, который показывает ЭТО, а не просто слова фразы. Фраза «под ним открывается полость в известняке» из рассказа о раскопках в пустыне значит провал грунта и пещеру в пустыне, а не абстрактную «дыру».

Для каждого фрагмента верни поисковые запросы НА АНГЛИЙСКОМ языке по лестнице от точного к общему:
- specific: что названо или показано прямо (объект, место, действие);
- related: смежный зримый образ, который реально бывает в стоках (предметы, процесс, крупный план, обстановка);
- setting: среда или обстановка (пейзаж, интерьер, инструменты);
- mood: атмосферный образ или зримая метафора по настроению фрагмента.
Главное — точность: лучше пустая строка, чем образ, не относящийся к тексту. Если в тексте названо конкретное место, народ, эпоха или объект, ОБЯЗАТЕЛЬНО включай его английское название (город, страну, регион) в specific и related, чтобы не находились случайные «похожие» кадры; setting тоже привязывай к региону или эпохе из текста (например "oman desert", а не просто "desert").
Правила запросов: 1-4 слова, существительные и прилагательные, как их пишут в тегах стоков; без кавычек, операторов и служебных слов; абстрактную мысль заменяй конкретным зримым образом. Не выдумывай то, чего нет в тексте, и не используй имена вымышленных персонажей и торговые марки. Если подходящего образа для уровня нет, верни пустую строку.
media: "video" если в тексте движение или процесс, "photo" если статичный объект или место, иначе "any".
avoid: до 5 английских слов, которых не должно быть в кадре (например cartoon, logo, text), только если это следует из текста.
named: true, если во фрагменте назван или подразумевается (по соседним фразам и контексту) реальный конкретный объект, место, памятник, археологический памятник, город, регион или событие. Такие фрагменты ищут и в Wikimedia Commons (настоящие фото), и в стоках, поэтому в specific и related пиши настоящее английское название, как оно было бы в названии файла Commons (например "Shisr ruins", "Ubar Oman", "Dhofar mountains").

insert: нужна ли здесь вообще стоковая вставка. Основной ряд ролика закрывают сгенерированные кадры, стоковая вставка лишь изредка подкрепляет рассказ. true ставь только если фрагмент называет или описывает реальное, зримое и документальное: конкретное место, объект, природное явление, процесс, предмет, исторический артефакт, который зритель с пользой увидит «вживую». false для рассуждений, оценок, переходов, вопросов, эмоций, диалогов, действий и мыслей героев, пересказа сюжета и всего абстрактного. Сомневаешься — false. Обычно вставка уместна не более чем в каждом четвёртом фрагменте; при insert=false запросы можно не заполнять.

Верни только JSON вида {"items":[{"id":1,"insert":false,"specific":"","related":"","setting":"","mood":"","media":"any","avoid":[],"named":false}]} для каждого переданного id."""


class AiPlanUnavailable(RuntimeError):
    """The AI plan could not be built; the caller falls back to the previous search."""


class _Row(BaseModel):
    model_config = ConfigDict(extra='ignore')
    id: int
    specific: str = ''
    related: str = ''
    setting: str = ''
    mood: str = ''
    media: Literal['video', 'photo', 'any'] = 'any'
    avoid: List[str] = Field(default_factory=list)
    named: bool = False
    insert: bool = True


class _Batch(BaseModel):
    model_config = ConfigDict(extra='ignore')
    items: List[_Row]


JUDGE_SYSTEM = """Ты строгий редактор стоковых вставок для видео. Дан контекст всей истории и для каждой фразы закадрового текста соседние фразы before/after: учитывай, что происходит в этой истории (место, эпоха, событие). Для каждой фразы дан список файлов: название и теги. Оставь ТОЛЬКО те файлы, которые по смыслу честно иллюстрируют именно эту фразу в этой истории (нужное место, эпоха, предмет, действие). Файл, который лишь отдалённо похож, относится к другой теме, к другому месту или эпохе, или случайно совпал словом, НЕ оставляй (например мяч для гольфа к фразе про полость в известняке). Лучше вернуть пустой список, чем сомнительный файл.
Верни только JSON {"items":[{"id":"...","keep":[номера файлов]}]} для каждого переданного id."""


class _Verdict(BaseModel):
    model_config = ConfigDict(extra='ignore')
    id: str
    keep: List[int] = Field(default_factory=list)


class _Verdicts(BaseModel):
    model_config = ConfigDict(extra='ignore')
    items: List[_Verdict]


def clean_query(value: Any) -> str:
    text = re.sub(r"[^A-Za-z0-9 '\-]", ' ', str(value or ''))
    words = text.split()[:5]
    return ' '.join(words)[:60].strip()


def _clean_avoid(values: List[str]) -> List[str]:
    result = []
    for value in values[:6]:
        word = clean_query(value).lower()
        if word and word not in result:
            result.append(word)
    return result


def api_key(service) -> str:
    try:
        settings = service.settings()
    except Exception:
        settings = {}
    value = settings.get('deepseek_api_key') if isinstance(settings, dict) else ''
    if not isinstance(value, str) or not value.strip():
        value = os.environ.get('DEEPSEEK_API_KEY') or ''
    return value.strip() if isinstance(value, str) else ''


def make_sdk(key: str):
    from openai import OpenAI
    from ..script_analysis.client import BASE_URL
    return OpenAI(api_key=key, base_url=BASE_URL, max_retries=0, timeout=120.0)


def _cache_dir(root) -> Optional[Path]:
    try:
        path = Path(root) / 'cache' / 'ai_stock'
        path.mkdir(parents=True, exist_ok=True)
        return path
    except (OSError, TypeError):
        return None


def _cost(usage) -> float:
    from ..script_analysis.stats import PRICE
    if usage is None:
        return 0.0
    hit = int(getattr(usage, 'prompt_cache_hit_tokens', 0) or 0)
    prompt = int(getattr(usage, 'prompt_tokens', 0) or 0)
    out = int(getattr(usage, 'completion_tokens', 0) or 0)
    cost = (Decimal(str(PRICE['in_miss'])) * max(0, prompt - hit) + Decimal(str(PRICE['in_hit'])) * hit
            + Decimal(str(PRICE['out'])) * out)
    return float(cost)


def ask_json(sdk, system: str, payload: Dict[str, Any], schema, *, max_tokens: int = BATCH_OUTPUT_TOKENS):
    """One bounded DeepSeek request, no retries. Shared by every optional AI helper outside the analyzer."""
    from ..script_analysis.client import MODEL
    messages = [{'role': 'system', 'content': system},
                {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]
    response = sdk.chat.completions.create(
        model=MODEL, messages=messages, temperature=.3, response_format={'type': 'json_object'},
        extra_body={'thinking': {'type': 'disabled'}}, max_tokens=max_tokens, stream=False)
    choice = response.choices[0] if response.choices else None
    if choice is None or choice.finish_reason != 'stop':
        raise AiPlanUnavailable('ответ ИИ оборван')
    try:
        parsed = schema.model_validate(json.loads(choice.message.content or ''))
    except (ValueError, ValidationError):
        raise AiPlanUnavailable('ответ ИИ не соответствует схеме') from None
    usage = response.usage
    return parsed, {'tokens_in': int(getattr(usage, 'prompt_tokens', 0) or 0),
                    'tokens_out': int(getattr(usage, 'completion_tokens', 0) or 0), 'cost_usd': _cost(usage)}


def _ask_batch(sdk, context: str, fragments: List[Dict[str, Any]]) -> Tuple[_Batch, Dict[str, Any]]:
    return ask_json(sdk, SYSTEM, {'context': context, 'fragments': fragments}, _Batch)


def _context(project: Dict[str, Any]) -> str:
    head = ' / '.join(str(project.get(key) or '').strip() for key in ('title', 'world') if project.get(key))
    names = lambda key: ', '.join(str(i.get('name') or '').strip() for i in (project.get(key) or [])[:12]
                                  if isinstance(i, dict) and i.get('name'))
    cast = '\n'.join(f'{label}: {value}' for label, value in
                     (('Места', names('locations')), ('Герои', names('characters'))) if value)
    return '\n'.join(part for part in (head, cast, str(project.get('story') or '')[:900]) if part).strip()[:1800]


def _neighbours(rows: List[Dict[str, Any]], index: int) -> Dict[str, str]:
    around = {}
    if index > 0:
        around['before'] = str(rows[index - 1].get('quote') or '')[:160]
    if index + 1 < len(rows):
        around['after'] = str(rows[index + 1].get('quote') or '')[:160]
    return around


def _entry(row: _Row) -> Dict[str, Any]:
    ladder = [(level, clean_query(getattr(row, level))) for level in LEVELS]
    seen, levels = set(), []
    for level, query in ladder:
        if query and query.lower() not in seen:
            seen.add(query.lower())
            levels.append((level, query))
    return {'levels': levels, 'media': row.media, 'named': bool(row.named), 'avoid': _clean_avoid(row.avoid),
            'insert': bool(row.insert) and bool(levels)}


def plan_queries(sdk, rows: List[Dict[str, Any]], project: Dict[str, Any], *, root=None,
                 cancellation: Optional[threading.Event] = None,
                 progress: Callable[[int, int], None] = lambda done, total: None
                 ) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any], List[str]]:
    """Return ({requirement_id: ladder}, usage, errors). Failed batches simply have no entry."""
    context = _context(project)
    size = max(BATCH, -(-len(rows) // MAX_BATCHES))
    batches = [rows[i:i + size] for i in range(0, len(rows), size)]
    cache = _cache_dir(root) if root is not None else None
    planned: Dict[str, Dict[str, Any]] = {}
    usage = {'tokens_in': 0, 'tokens_out': 0, 'cost_usd': 0.0, 'cached_batches': 0, 'requests': 0}
    errors: List[str] = []

    def run(batch):
        fragments = [dict({'id': n, 'text': str(r.get('quote') or '')[:500]}, **_neighbours(rows, rows.index(r)))
                     for n, r in enumerate(batch, 1)]
        key = hashlib.sha256(json.dumps([PLAN_VERSION, context, fragments], ensure_ascii=False).encode()).hexdigest()
        path = cache / f'{key}.json' if cache else None
        if path and path.is_file():
            try:
                parsed = _Batch.model_validate(json.loads(path.read_text('utf-8')))
                return batch, parsed, None
            except (OSError, ValueError, ValidationError):
                pass
        parsed, used = _ask_batch(sdk, context, fragments)
        if path:
            try:
                path.write_text(parsed.model_dump_json(), 'utf-8')
            except OSError:
                pass
        return batch, parsed, used

    done = 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(run, batch) for batch in batches]
        for future in as_completed(futures):
            if cancellation is not None and cancellation.is_set():
                break
            try:
                batch, parsed, used = future.result()
            except AiPlanUnavailable as error:
                errors.append(str(error))
            except Exception as error:  # transport errors never carry the key; keep the type only
                errors.append(type(error).__name__)
            else:
                if used is None:
                    usage['cached_batches'] += 1
                else:
                    usage['requests'] += 1
                    for field in ('tokens_in', 'tokens_out'):
                        usage[field] += used[field]
                    usage['cost_usd'] = round(usage['cost_usd'] + used['cost_usd'], 6)
                for item in parsed.items:
                    if 1 <= item.id <= len(batch):
                        entry = _entry(item)
                        if entry['levels']:
                            planned[batch[item.id - 1]['id']] = entry
            done += 1
            progress(done, len(batches))
    return planned, usage, errors


def apply_plan(db, rows: List[Dict[str, Any]], planned: Dict[str, Dict[str, Any]]) -> None:
    """Persist the ladders so the user can see and edit them in the plan."""
    with db.transaction() as conn:
        for row in rows:
            entry = planned.get(row['id'])
            if not entry:
                continue
            existing = json.loads(row.get('forbidden_substitutions_json') or '[]')
            forbidden = list(dict.fromkeys([*existing, *entry['avoid']]))
            conn.execute(
                'UPDATE material_search_requirements SET generated_queries_json=?, forbidden_substitutions_json=?, '
                'requested_role=? WHERE id=?',
                (json.dumps([q for _, q in entry['levels']], ensure_ascii=False),
                 json.dumps(forbidden, ensure_ascii=False), 'illustrative', row['id']))


# ---------------------------------------------------------------- ranking

def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def tokens(text: str) -> set:
    return {_stem(w) for w in re.findall(r'[a-z]{3,}', str(text or '').lower()) if w not in _STOP}


def item_text(item: Dict[str, Any]) -> str:
    meta = item.get('provider_metadata') or {}
    return f"{item.get('title', '')} {item.get('description', '')} {meta.get('categories', '')}"


def coverage(query: str, text_tokens: set) -> float:
    wanted = tokens(query)
    return len(wanted & text_tokens) / len(wanted) if wanted else 0.0


MIN_WIDTH = 960          # мельче — мыло во весь экран
MIN_VIDEO_ASPECT = 1.3   # 4:3 и шире; 9:16 и 1:1 не предлагаются


def landscape(item: Dict[str, Any]) -> bool:
    width, height = int(item.get('width') or 0), int(item.get('height') or 0)
    return not width or not height or width / height >= MIN_VIDEO_ASPECT


def score(item: Dict[str, Any], level: str, query: str, position: int, total: int, *,
          avoid: List[str], duration_ms: int) -> float:
    text_tokens = tokens(item_text(item))
    if any(_stem(word) in text_tokens for word in avoid if ' ' not in word):
        return 0.0
    if item.get('media_type') not in ('photo', 'video'):
        return 0.0
    width = int(item.get('width') or 0)
    if 0 < width < MIN_WIDTH:
        return 0.0
    if item.get('media_type') == 'video' and (item.get('duration_ms') or 0) < (duration_ms or 0):
        return 0.0
    if item.get('media_type') == 'video' and not landscape(item):
        return 0.0      # вертикальное/квадратное видео во весь кадр 16:9 встаёт узкой полосой
    # Только реальное совпадение слов запроса с названием/тегами файла: без «бесплатной» базы,
    # иначе проходят ролики, не связанные с темой.
    wanted = tokens(query)
    # В Commons подписи — это названия файлов и описания, а не теги; там достаточно совпадения названия.
    needed = 1 if item.get('provider') == 'commons' else min(2, len(wanted))
    if len(wanted & text_tokens) < needed:
        return 0.0      # одно общее слово из нескольких («hole» -> мяч для гольфа) не доказывает тему
    share = coverage(query, text_tokens)
    if item.get('provider') == 'commons':
        share = .6 + .4 * share     # Commons сам ищет по описанию; смысл затем проверяет ИИ-судья
    base = WEIGHTS[level] * share
    soft = .04 if 0 < width < 1280 else .02 if 0 < width < 1920 else 0      # при равном смысле — файл крупнее
    return round(max(0.0, base - .1 * position / max(total, 1) - soft), 3)


def _identity(item: Dict[str, Any]) -> str:
    return item.get('canonical_source_id') or f"{item.get('provider')}:{item.get('media_type')}:{item.get('external_id')}"


def _media_types(media: str, widen: bool) -> Tuple[str, ...]:
    if widen or media == 'any':
        return ('photo', 'video')
    return (media,)


def _entries(rows, meta, providers, level_names, widen, already):
    out = []
    for row in rows:
        entry = meta.get(row['id'])
        if not entry or not entry.get('insert', True):
            continue
        for level, query in entry['levels']:
            if level not in level_names:
                continue
            if 'pixabay' in providers:
                for media in _media_types(entry['media'], widen):
                    out.append(('pixabay', media, query))
            # Названные реальные места и объекты ищем и в Commons (там есть настоящие фото), и в стоках.
            if 'commons' in providers and entry['named'] and level in ('specific', 'related'):
                out.append(('commons', 'photo', query))
    return [e for e in dict.fromkeys(out) if e not in already]


def _candidates(row, entry, results) -> Dict[str, Dict[str, Any]]:
    best: Dict[str, Dict[str, Any]] = {}
    queries = {query: level for level, query in entry['levels']}
    for (provider, media, query), items in results.items():
        level = queries.get(query)
        if level is None:
            continue
        for position, item in enumerate(items):
            value = score(item, level, query, position, len(items), avoid=entry['avoid'],
                          duration_ms=row.get('duration_ms') or 0)
            identity = _identity(item)
            if value > best.get(identity, {}).get('scenario_relevance', 0.0):
                best[identity] = dict(item, scenario_relevance=value, ai_query=query, ai_level=level)
    return best


def assign(rows, meta, results, excluded=()) -> Dict[str, List[Dict[str, Any]]]:
    """Two passes: every fragment gets its best candidate first, then up to PER_FRAGMENT."""
    pools = {}
    for row in rows:
        entry = meta.get(row['id'])
        if entry and entry.get('insert', True):
            pool =[c for c in _candidates(row, entry, results).values()
                    if c['scenario_relevance'] >= ACCEPT and _identity(c) not in excluded]
            pools[row['id']] = sorted(pool, key=lambda c: -c['scenario_relevance'])
    used, chosen = set(), {}
    for cap in (1, PER_FRAGMENT):
        # Во втором проходе сначала берём файл из ДРУГОГО источника: если есть и Commons, и Pixabay,
        # фраза получает по варианту из каждого.
        def other_source(rid, candidate):
            return 0 if candidate.get('provider') not in {c.get('provider') for c in chosen.get(rid, ())} else 1
        edges = sorted(((c['scenario_relevance'], rid, c) for rid, pool in pools.items() for c in pool),
                       key=lambda e: (other_source(e[1], e[2]) if cap > 1 else 0, -e[0]))
        for _, rid, candidate in edges:
            identity = _identity(candidate)
            if identity in used or len(chosen.get(rid, ())) >= cap:
                continue
            chosen.setdefault(rid, []).append(candidate)
            used.add(identity)
    return chosen


def judge(sdk, rows: List[Dict[str, Any]], project: Dict[str, Any],
          chosen: Dict[str, List[Dict[str, Any]]]) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any], int]:
    """Second, semantic pass: the model keeps only files that truly illustrate the fragment.
    A failed batch keeps its candidates (the word filter has already run). Returns (kept, usage, failed_batches)."""
    quotes = {str(r['id']): str(r.get('quote') or r.get('text') or '')[:400] for r in rows}
    order = {str(r['id']): _neighbours(rows, n) for n, r in enumerate(rows)}
    ids = [rid for rid in chosen if chosen[rid]]
    kept = {rid: list(chosen[rid]) for rid in chosen}
    usage = {'tokens_in': 0, 'tokens_out': 0, 'cost_usd': 0.0}
    failed = 0
    context = _context(project)
    for start in range(0, len(ids), JUDGE_BATCH):
        batch = ids[start:start + JUDGE_BATCH]
        payload = {'context': context, 'fragments': [
            {'id': rid, 'text': quotes.get(rid, ''), **order.get(rid, {}),
             'files': [{'n': i + 1, 'title': str(c.get('title') or '')[:100], 'tags': str(c.get('description') or '')[:140]}
                       for i, c in enumerate(chosen[rid])]} for rid in batch]}
        try:
            verdicts, used = ask_json(sdk, JUDGE_SYSTEM, payload, _Verdicts, max_tokens=4096)
        except Exception as error:
            log.warning('AI stock judge failed: %s', type(error).__name__)
            failed += 1
            continue
        for key in usage:
            usage[key] += used[key]
        answered = {str(v.id): set(v.keep) for v in verdicts.items}
        for rid in batch:
            if rid in answered:
                kept[rid] = [c for i, c in enumerate(chosen[rid]) if i + 1 in answered[rid]]
    return {rid: items for rid, items in kept.items() if items}, usage, failed


def collect(providers: Dict[str, Any], rows: List[Dict[str, Any]], meta: Dict[str, Dict[str, Any]],
            cancellation: threading.Event, progress: Callable[[int, int, str, str], None],
            excluded=()) -> Tuple[Dict[str, List[Dict[str, Any]]], int, List[str]]:
    """Run the ladder in rounds; later rounds only search fragments that still lack candidates."""
    from ..stock_secrets import sanitize_error
    results: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    errors: Dict[str, str] = {}
    successful = done = 0
    # Атмосферный уровень (mood) не ищем: он даёт «красивое, но не про это».
    rounds = [(('specific', 'related'), False), (('setting',), True)]

    def fetch(entry):
        if cancellation.is_set():
            return ()
        name, media, query = entry
        filters = {'media_type': media, 'per_page': 20}
        if name == 'commons':
            filters['include_rendered_svg'] = True
        response = providers[name].search(query=query, filters=filters, cancellation=cancellation)
        if response.get('ok') is False:
            raise RuntimeError(response.get('error') or 'Источник не ответил')
        return response.get('items', ())

    for level_names, widen in rounds:
        lacking = [row for row in rows if meta.get(row['id']) and meta[row['id']].get('insert', True) and
                   sum(c['scenario_relevance'] >= ACCEPT
                       for c in _candidates(row, meta[row['id']], results).values()) < ENOUGH]
        entries = _entries(lacking, meta, providers, level_names, widen, results)[:max(0, MAX_SEARCHES - len(results))]
        if not entries:
            continue
        total = done + len(entries)
        with ThreadPoolExecutor(max_workers=SEARCH_WORKERS) as pool:
            pending = {pool.submit(fetch, entry): entry for entry in entries}
            for future in as_completed(pending):
                entry = pending[future]
                if cancellation.is_set():
                    for job in pending:
                        job.cancel()
                    return {}, done, []
                try:
                    results[entry] = list(future.result())
                    successful += 1
                except Exception as error:
                    results[entry] = []
                    errors[entry[0]] = sanitize_error(str(error))
                done += 1
                progress(done, total, entry[0], entry[2])
    if not successful and errors:
        raise RuntimeError(' · '.join(f'{name}: {reason}' for name, reason in errors.items()))
    return assign(rows, meta, results, excluded), done, sorted(errors)
