"""Ideas for search queries: what YouTube suggests to viewers who type the topic."""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .languages import RUSSIAN, detect
from .youtube import UA


def _suggest_one(q: str, language=RUSSIAN) -> list[str]:
    url = ("https://suggestqueries.google.com/complete/search?client=firefox&ds=yt"
           + f"&hl={language.code}&gl={language.country}&q="
           + urllib.parse.quote(q))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        data = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "ignore"))
        return [x for x in data[1] if isinstance(x, str)]
    except Exception:
        return []


def suggest_queries(seed: str, deep: bool = True, language=RUSSIAN) -> list[tuple[str, int]]:
    """Подсказки поиска YouTube по слову: [(запрос, сколько раз встретился)], лучшие сверху.

    Без квоты API. deep=True -- ещё и «слово + а..я» (как люди дописывают запрос)."""
    seed = seed.strip().lower()
    if not seed:
        return []
    queries = [t.format(s=seed) for t in language.suggest]
    if deep:
        queries += [f"{seed} {ch}" for ch in language.alphabet]
    score: Counter = Counter()
    first_seen: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for qi, res in enumerate(ex.map(lambda q: _suggest_one(q, language), queries)):
            for pos, sug in enumerate(res):
                sug = sug.strip().lower()
                # Короткий запрос редко выдаёт свой язык, поэтому вне русского отсеиваются только явно чужие.
                alien = not language.owns(sug) if language.russian else (
                    detect(sug) in {"ru", "other", "en"} - {language.code})
                if alien or sug == seed:
                    continue
                score[sug] += 10 - min(pos, 9)  # выше в подсказках -- популярнее
                first_seen.setdefault(sug, qi * 100 + pos)
    return sorted(score.items(), key=lambda kv: (-kv[1], first_seen[kv[0]]))


GROUP_LIMITS = {"top": 20, "more": 40, "near": 20}


def group_queries(seed: str, hints: list[tuple[str, int]], language=RUSSIAN) -> list[dict]:
    """Подсказки без повторов и по группам: top -- YouTube предлагает чаще всего, more -- реже,
    near -- соседние темы, где слов самой темы нет."""
    def meaning(text):
        return frozenset(w.lower()[:5] for w in language.words(text) if w.lower() not in language.linking)

    theme, seen, groups = meaning(seed), set(), {name: [] for name in GROUP_LIMITS}
    for query, weight in hints:
        words = meaning(query)
        if len(query) > 150 or words <= theme or words in seen:
            continue    # «катастрофа катастрофа» или «катастрофы в ссср» после «катастрофы ссср»
        seen.add(words)
        # Больше 10 очков набирает только запрос, который YouTube подсказал несколько раз.
        name = "top" if weight > 10 else "more" if words & theme else "near"
        if name == "top" and len(groups["top"]) >= GROUP_LIMITS["top"]:
            name = "more"
        if len(groups[name]) < GROUP_LIMITS[name]:
            groups[name].append({"query": query, "group": name})
    return [item for items in groups.values() for item in items]
