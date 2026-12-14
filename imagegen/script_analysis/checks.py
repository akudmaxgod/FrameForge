"""Universal, model-free sanity checks of an analysis result.

The checks look only at the structure of the breakdown (scenes, places, characters), never at the
genre, language or niche of the text, and they never call a provider. A check that does not apply
to the result (for example place checks for an essay without any places) stays silent.
Findings are warnings: they never change the analysis."""
import re
import unicodedata

from .schemas import Registry, Scene

PREFIX = 'Проверка структуры: '
MAX_WARNINGS = 12
_WORDS = re.compile(r'[^\W_]+', re.UNICODE)


def _tokens(value: str) -> frozenset:
    text = unicodedata.normalize('NFKC', value or '').casefold()
    return frozenset(_WORDS.findall(text))


def _same_word(a: str, b: str) -> bool:
    """Equal words or the same word with a different ending (any language, no dictionary)."""
    if a == b:
        return True
    common = 0
    for x, y in zip(a, b):
        if x != y:
            break
        common += 1
    return common >= max(4, min(len(a), len(b)) - 2)


def _numbers(indexes: list[int], limit: int = 6) -> str:
    shown = ', '.join(str(i + 1) for i in indexes[:limit])
    return shown + (f' и ещё {len(indexes) - limit}' if len(indexes) > limit else '')


def check_analysis(registry: Registry, scenes: list[Scene], *, script_length: int | None = None) -> list[str]:
    findings: list[str] = []
    locations = {l.id: l for l in registry.locations}
    characters = {c.id: c for c in registry.characters}

    # 1. Scenes without a place, but only when the text has places at all.
    if locations:
        missing = [i for i, s in enumerate(scenes) if not s.location_id]
        if missing:
            share = len(missing) / len(scenes)
            findings.append(f'сцены без места: {_numbers(missing)} ({round(share * 100)}%). '
                            'Для таких кадров изображение придумывает место само.')

    # 2. A single scene in another place between two scenes in the same place, with shared cast.
    for i in range(1, len(scenes) - 1):
        before, here, after = scenes[i - 1], scenes[i], scenes[i + 1]
        if not (before.location_id and here.location_id and after.location_id):
            continue
        if before.location_id != after.location_id or here.location_id == before.location_id:
            continue
        cast = set(here.character_ids)
        if (not cast and not before.character_ids and not after.character_ids) or \
                (cast & set(before.character_ids) and cast & set(after.character_ids)):
            name = locations[here.location_id].name if here.location_id in locations else here.location_id
            other = locations[before.location_id].name if before.location_id in locations else before.location_id
            findings.append(f'сцена {i + 1}: место «{name}» между двумя сценами в «{other}» с теми же героями; '
                            'возможен ложный переход.')

    # 3. Near-duplicate place names: the same place may have been registered twice.
    items = [(l.id, l.name, _tokens(l.name)) for l in registry.locations if _tokens(l.name)]
    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            small, large = sorted((items[a], items[b]), key=lambda x: len(x[2]))
            if all(any(_same_word(word, other) for other in large[2]) for word in small[2]):
                findings.append(f'места «{small[1]}» и «{large[1]}» похожи: возможно, это одно место '
                                'и кадры получат разные локации.')

    # 4. Registered main/supporting characters and places that no scene uses.
    used_characters = {c for s in scenes for c in s.character_ids}
    unused = [c.name for c in registry.characters
              if c.id not in used_characters and c.role in ('protagonist', 'antagonist', 'supporting')]
    if unused:
        findings.append('герои реестра без единой сцены: ' + ', '.join(f'«{n}»' for n in unused[:6]) + '.')
    used_locations = {s.location_id for s in scenes}
    unused_places = [l.name for l in registry.locations if l.id not in used_locations]
    if unused_places and len(unused_places) >= max(2, len(registry.locations) // 3):
        findings.append('места реестра без единой сцены: ' +
                        ', '.join(f'«{n}»' for n in unused_places[:6]) + '. Возможно, часть текста не разобрана.')

    # 5. A scene without present characters whose summary names a registered character.
    names = [(c.id, _tokens(c.name)) for c in characters.values() if _tokens(c.name)]
    named_only = []
    for i, scene in enumerate(scenes):
        if scene.character_ids:
            continue
        words = _tokens(scene.summary)
        if any(tokens and tokens <= words for _, tokens in names):
            named_only.append(i)
    if named_only:
        findings.append(f'сцены {_numbers(named_only)}: в описании назван герой, но в списке присутствующих никого '
                        'нет. Если герой в кадре, он будет нарисован безымянным.')

    # 6. Consecutive scenes with the same summary.
    repeated = [i for i in range(1, len(scenes))
                if _tokens(scenes[i].summary) and _tokens(scenes[i].summary) == _tokens(scenes[i - 1].summary)]
    if repeated:
        findings.append(f'сцены {_numbers(repeated)} повторяют описание предыдущей.')

    # 7. Very few scenes for a long text: material is likely merged or lost.
    if script_length and scenes and script_length / len(scenes) > 8000:
        findings.append(f'в среднем {round(script_length / len(scenes))} символов текста на сцену: '
                        'сцены слишком крупные, часть событий могла быть пропущена.')

    # 8. Missing durations.
    zero = [i for i, s in enumerate(scenes) if s.duration_sec == 0]
    if len(zero) > 0.3 * len(scenes):
        findings.append(f'у {len(zero)} из {len(scenes)} сцен не указана длительность.')

    findings = [PREFIX + text for text in findings]
    if len(findings) > MAX_WARNINGS:
        extra = len(findings) - MAX_WARNINGS
        findings = findings[:MAX_WARNINGS] + [PREFIX + f'ещё замечаний: {extra}.']
    return findings
