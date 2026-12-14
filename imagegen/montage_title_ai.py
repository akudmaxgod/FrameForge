"""Named people and places for montage captions, extracted by one bounded DeepSeek pass.

Every answer is checked against the narration itself: a name that is not written in the
fragment is dropped, and a role is kept only when its words are in the fragment too.
"""
import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

log = logging.getLogger(__name__)

VERSION = 'title-names/1'
BATCH = 40
MAX_BATCHES = 6
_CAPITAL_WORD = re.compile(r'\b[A-ZА-ЯЁ][a-zа-яё-]{2,}')

SYSTEM = """Ты помогаешь видеомонтажёру ставить подписи в кадре. Из фрагментов закадрового текста выпиши названные в них конкретные ИМЕНА.
kind=person: реальный или вымышленный человек или персонаж, названный именем или прозвищем.
kind=place: конкретное географическое место: город, страна, остров, река, гора, здание, достопримечательность.
Не включай общие слова (город, деревня, император), должности без имени, народы, организации, события и произведения.
Для каждого имени верни: surface - как оно написано в тексте, ДОСЛОВНО; text - то же имя в именительном падеже для подписи (до 4 слов); kind; role - краткое описание человека (до 5 слов) ТОЛЬКО если оно прямо сказано в этом фрагменте, иначе пустая строка.
Верни только JSON {"items":[{"id":1,"names":[{"surface":"","text":"","kind":"person","role":""}]}]}. Для фрагмента без имён names пустой."""


class _Name(BaseModel):
    model_config = ConfigDict(extra='ignore')
    surface: str = ''
    text: str = ''
    kind: Literal['person', 'place'] = 'person'
    role: str = ''


class _Item(BaseModel):
    model_config = ConfigDict(extra='ignore')
    id: int
    names: List[_Name] = Field(default_factory=list)


class _Batch(BaseModel):
    model_config = ConfigDict(extra='ignore')
    items: List[_Item]


def worth_asking(quote: str) -> bool:
    """Cheap local filter: a fragment without any capitalised word cannot hold a name."""
    return bool(_CAPITAL_WORD.search(quote or ''))


def _words(value: str) -> List[str]:
    return re.findall(r'[a-zа-яё]{2,}', str(value).casefold())


def _prefix_match(a: str, b: str) -> bool:
    size = min(len(a), len(b), 5)
    return size >= 2 and a[:size] == b[:size]


def _covered(words: List[str], source: List[str]) -> bool:
    return bool(words) and all(any(_prefix_match(word, other) for other in source) for word in words)


def ground(name: _Name, quote: str, specific) -> Optional[Dict[str, str]]:
    """Return a caption entry only when the narration really contains the name."""
    surface, text = name.surface.strip(), ' '.join(name.text.split())
    if not surface or surface.casefold() not in quote.casefold():
        return None
    if not (2 <= len(text) <= 84) or not specific(text):
        return None
    if not _covered(_words(text), _words(surface)):
        return None
    role = ' '.join(name.role.split())
    if role and (len(role) > 78 or not _covered([w for w in _words(role) if len(w) >= 4], _words(quote))):
        role = ''
    return {'kind': name.kind, 'text': text, 'subtitle': role.capitalize() if role else '',
            'position': quote.casefold().find(surface.casefold())}


def extract(sdk, fragments: Dict[str, str], specific, *, root=None) -> tuple:
    """fragments {clip_id: quote} -> ({clip_id: [entries]}, usage). Failed batches are skipped."""
    from .material_search import ai_stock
    keys = [key for key, quote in fragments.items() if worth_asking(quote)]
    size = max(BATCH, -(-len(keys) // MAX_BATCHES))
    batches = [keys[i:i + size] for i in range(0, len(keys), size)]
    cache = ai_stock._cache_dir(root) if root is not None else None
    result: Dict[str, List[Dict[str, str]]] = {}
    usage = {'tokens_in': 0, 'tokens_out': 0, 'cost_usd': 0.0, 'requests': 0}

    def run(batch):
        payload = [{'id': n, 'text': fragments[key][:600]} for n, key in enumerate(batch, 1)]
        digest = hashlib.sha256(json.dumps([VERSION, payload], ensure_ascii=False).encode()).hexdigest()
        path = cache / f'names-{digest}.json' if cache else None
        if path and path.is_file():
            try:
                return batch, _Batch.model_validate(json.loads(path.read_text('utf-8'))), None
            except (OSError, ValueError):
                pass
        parsed, used = ai_stock.ask_json(sdk, SYSTEM, {'fragments': payload}, _Batch, max_tokens=8192)
        if path:
            try:
                path.write_text(parsed.model_dump_json(), 'utf-8')
            except OSError:
                pass
        return batch, parsed, used

    with ThreadPoolExecutor(max_workers=3) as pool:
        for future in as_completed([pool.submit(run, batch) for batch in batches]):
            try:
                batch, parsed, used = future.result()
            except Exception as error:
                log.warning('Caption names batch skipped: %s', type(error).__name__)
                continue
            if used:
                usage['requests'] += 1
                for field in ('tokens_in', 'tokens_out'):
                    usage[field] += used[field]
                usage['cost_usd'] = round(usage['cost_usd'] + used['cost_usd'], 6)
            for item in parsed.items:
                if not 1 <= item.id <= len(batch):
                    continue
                key = batch[item.id - 1]
                entries = [entry for name in item.names if (entry := ground(name, fragments[key], specific))]
                if entries:
                    result[key] = entries
    return result, usage
