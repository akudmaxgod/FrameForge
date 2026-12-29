"""Small slips of a paid answer about people, places and scenes.

One extra field, one empty value or an odd id among a hundred people used to throw the
whole answer away. The strict schema stays: this only brings such an answer to it, and
an answer without its lists is still refused.
"""
import json
import re

from pydantic import ValidationError

from .schemas import Breakdown, Character, Location, Prop, Registry, Scene

_ROLES = {'main': 'protagonist', 'hero': 'protagonist', 'villain': 'antagonist', 'secondary': 'supporting'}
_CHOICES = {
    'role': (('protagonist', 'antagonist', 'supporting', 'minor'), 'minor'),
    'entity_type': (('human', 'animal', 'creature', 'group', 'object', 'unknown'), 'unknown'),
    'identity_scope': (('individual', 'generic', 'collective', 'unspecified'), 'unspecified'),
    'int_ext': (('INT', 'EXT', 'INT/EXT'), 'INT/EXT'),
}


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, list):
        return ', '.join(filter(None, map(_text, value)))
    return ''


def _texts(value):
    return [t for t in map(_text, value if isinstance(value, list) else [value]) if t]


def _choice(field, value):
    allowed, default = _CHOICES[field]
    word = _text(value).strip()
    word = word.upper().replace('.', '') if field == 'int_ext' else _ROLES.get(word.lower(), word.lower())
    return word if word in allowed else default


def _records(rows, model, prefix):
    rows = [row for row in rows if isinstance(row, dict) and _text(row.get('name')).strip()]
    pattern = re.compile(rf'{prefix}_[a-z0-9]+(?:_[a-z0-9]+)*')
    ids = [_text(row.get('id')).strip().lower().replace('-', '_') for row in rows]
    taken, spare, result = {i for i in ids if pattern.fullmatch(i)}, 0, []
    for row, own in zip(rows, ids):
        if not pattern.fullmatch(own):
            spare += 1
            while f'{prefix}_{spare}' in taken:
                spare += 1
            own = f'{prefix}_{spare}'
            taken.add(own)
        clean = {'id': own}
        for field in model.model_fields:
            if field in _CHOICES:
                if field in row or model.model_fields[field].is_required():
                    clean[field] = _choice(field, row.get(field))
            elif field == 'aliases':
                clean[field] = _texts(row.get(field))
            elif field != 'id':
                clean[field] = _text(row.get(field))
        result.append(clean)
    return result


def _registry(data):
    if not isinstance(data.get('characters'), list) or not isinstance(data.get('locations'), list):
        return None
    props = data.get('props') if isinstance(data.get('props'), list) else []
    return {**{key: _text(data.get(key)) for key in ('title', 'logline', 'genre')},
            'characters': _records(data['characters'], Character, 'ch'),
            'locations': _records(data['locations'], Location, 'loc'), 'props': _records(props, Prop, 'pr')}


def _breakdown(data):
    if not isinstance(data.get('scenes'), list) or not all(isinstance(row, dict) for row in data['scenes']):
        return None
    scenes = []
    for position, row in enumerate(data['scenes']):
        if not _text(row.get('summary')).strip():       # a scene without its content is a loss, not a slip
            return None
        number = lambda value, default: int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else default
        scenes.append({**{field: _text(row.get(field)) for field in Scene.model_fields},
                       'index': number(row.get('index'), position), 'duration_sec': number(row.get('duration_sec'), 0),
                       'character_ids': _texts(row.get('character_ids'))})
    return {'scenes': scenes}


def repaired(data, schema):
    """The answer in the form of `schema`, or None when it is not a slip but a loss."""
    fix = {Registry: _registry, Breakdown: _breakdown}.get(schema)
    if not fix or not isinstance(data, dict):
        return None
    try:
        clean = fix(data)
        return schema.model_validate(clean) if clean else None
    except (ValidationError, ValueError, OverflowError):
        return None


def saved_answer(directory, script_hash, phase, schema):
    """(answer, length) of the last refused answer to the same question: it is paid for, so it is read before asking again."""
    try:
        files = sorted(directory.glob(f'{script_hash}.{phase}.*.failed.json'), key=lambda p: p.stat().st_mtime, reverse=True)
        raw = json.loads(files[0].read_text(encoding='utf-8'))['raw'] if files else ''
        data = json.loads(raw) if raw else None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None, 0
    try:
        return schema.model_validate(data), len(raw)
    except ValidationError:
        return repaired(data, schema), len(raw or '')


_KIN_GROUP = re.compile(r'^(семья|семейство|родственники|родные|близкие|родители|дети|друзья|the family of|family of)\s+(\S.*)$', re.I)


def without_noise(registry, script):
    """The model sometimes adds "the family of X" for everybody in the story, though the story never speaks of them.

    Every such record is paid for again in the later questions and hides the real people.
    """
    text = script.casefold()
    def told(name, group):
        kin, owners = group[1].casefold()[:4], [w[:max(3, len(w) - 2)] for w in re.findall(r'\w{3,}', group[2].casefold())]
        near = r'(?:\W+\w+){0,4}?\W+'
        return name.casefold() in text or any(re.search(rf'(?<!\w){a}\w*{near}{b}', text) for o in map(re.escape, owners) for a, b in ((kin, o), (o, kin)))
    kept = [c for c in registry.characters if not (group := _KIN_GROUP.match(c.name.strip())) or told(c.name, group)]
    # One or two may be meant by "his family"; a whole row of them is a slip.
    return registry if len(registry.characters) - len(kept) < 3 else registry.model_copy(update={'characters': kept})
