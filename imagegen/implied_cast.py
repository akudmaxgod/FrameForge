"""People a frame shows without naming them.

The story is cut into short frames after the analyzer has split it into scenes.
A frame links only the people its own few words name, so "maybe they looked at
the wrong price" links nobody although the analyzer placed both the buyer and
the cashier in that scene. Without a link no portrait is attached, and the
image model draws strangers.

The people of a frame's scene are therefore still there. This module tells who
they are, for any style and any story. The frame keeps its own declared cast:
the scene only answers "who would it be", it never states that somebody acts.
"""
import re

from .domain import is_nonhuman_character, people_count_unresolved

# Several people share a scene: only those met this close may be in view too.
# A frame that names somebody needs less help than one that names nobody.
NEAR = 6
NEAR_NAMED = 3

# The text has a person of its own here, so the scene must not claim the part.
_SOMEBODY = re.compile(
    r'\b(?:человек\w*|люд(?:и|ей|ям|ях|ьми)|мужчин\w*|женщин\w*|девушк\w*|девочк\w*|мальчик\w*|парн(?:и|ей|ю|я|ем)|парень|'
    r'старик\w*|старух\w*|реб[её]н(?:ок|к\w+)|дет(?:и|ей|ям|ях|ьми)|'
    r'от(?:ец|ца|цу|цом|це|цы|цов)|мать|матер\w+|сын(?:а|у|ом|е|овья|овей)?|дочь|дочер\w+|брат(?:а|у|ом|е|ья|ьев)?|сестр\w+|'
    r'муж(?:а|у|ем|ья|ей)?|жен(?:а|ы|е|у|ой)|родител\w+|друг|друзь\w+|подруг\w*|сосед(?:а|у|ом|и|ей|ям|ка|ки|ку|кой)?|гост(?:ь|я|и|ей|ю)|'
    r'корол(?:ь|я|ю|ем|и|ей)|королев\w*|корол\w*|цар(?:ь|я|ю|ём|ем|и|ей)|императ\w+|княз\w+|принц\w*|рыцар\w*|воин\w*|солдат\w*|'
    r'слуг\w*|служанк\w*|врач\w*|учител\w*|полицейск\w+|продав\w+|водител\w*|прохож\w+|незнаком\w+|покупател\w*|'
    r'кто-то|кто-нибудь|один из|одна из|следующ(?:ий|ая|его)|(?:другой|третий|другая|третья)\s+\w+(?:л|ла|лся|лась|ет|ит)|они|'
    r'man|men|woman|women|people|person|child|children|boy|girl|father|mother|son|daughter|brother|sister|husband|wife|'
    r'friends?|neighbou?rs?|king|queen|prince|princess|soldiers?|guards?|servants?|doctor|teacher|strangers?|someone|somebody|they)\b', re.I)
_VIEWER = re.compile(r'\b(?:вы|вас|вам|вами|ваш\w*|you|your|yours)\b', re.I)
_HE = re.compile(r'\b(?:он|его|ему|него|нему|н[её]м|he|him|his)\b', re.I)
_SHE = re.compile(r'\b(?:она|е[её]|ей|не[её]|ней|she|her|hers)\b', re.I)
# A name inside the sentence that the cast does not know.
_NAME = re.compile(r'(?<=[а-яёa-z,] )[А-ЯЁA-Z][а-яёa-z]+')


def _episodes(project):
    import json
    meta = project.get('analysis_metadata') or {}
    if isinstance(meta, str):
        meta = json.loads(meta)
    return ((meta.get('diagnostics') or {}).get('storyboard') or {}).get('semantic_episodes') or []


def _place(data):
    return data.get('location_ref') or data.get('location')


def _episode(data):
    return (data.get('storyboard_frame') or {}).get('semantic_episode')


def _present(episodes, index, people):
    """Names the analyzer put into scene `index` (1-based)."""
    if type(index) is not int or not 1 <= index <= len(episodes):
        return []
    episode = episodes[index - 1]
    ids = {c.get('id'): n for n, c in people.items()} | {c.get('cast_id'): n for n, c in people.items() if c.get('cast_id')}
    found = [ids.get(i) for i in episode.get('character_ids') or []] + list(episode.get('characters') or [])
    return list(dict.fromkeys(n for n in found if n in people))


def _scene_people(episodes, index, people):
    present = _present(episodes, index, people)
    if present or type(index) is not int or not 1 < index < len(episodes):
        return present
    # Somebody present both before and after, in the same place, has not left.
    before, here, after = episodes[index - 2:index + 1]
    if _place(here) and _place(before) == _place(here) == _place(after):
        later = _present(episodes, index + 1, people)
        return [n for n in _present(episodes, index - 1, people) if n in later]
    return []


def _told_to_viewer(frames):
    """A story told as "you do this": whoever is not named is the hero."""
    spoken = sum(bool(_VIEWER.search(f['data'].get('source_quote') or '')) for f in frames)
    return spoken * 4 >= len(frames)


def _certain(text, lead, present, people, gaps, frames):
    """Is the unnamed person of this text surely the lead of the scene?"""
    if _SOMEBODY.search(text) or _NAME.search(text):
        return False
    leads = [n for n in present if people[n].get('role') == 'protagonist']
    if len(present) > 1 and (leads != [lead] or not _told_to_viewer(frames)
                             and any(min(gaps[n], default=10**6) <= min(gaps[lead], default=10**6) for n in present if n != lead)):
        return False
    he, she = _HE.search(text), _SHE.search(text)
    if not he and not she:
        return True
    from .entity_identity import gender
    return len(present) == 1 and gender(people[lead]) == ('femn' if she else 'masc') and not (he and she)


def implied_cast(project, scenes, scene):
    """[(character, is_main)] to attach to `scene` besides its declared cast."""
    data = scene['data']
    draft = data.get('storyboard_frame') or {}
    status = (draft.get('visual_source_context') or {}).get('status', 'event')
    if not people_count_unresolved(data) or data.get('manual_prompt'):
        return []
    # The analyzer has decided this frame and written its line: who is not in it was left out on purpose.
    decided = data.get('frame_cast') or {}
    if decided.get('show'):
        return []
    # "If the price were larger" still happens to the people of the scene. News,
    # comparisons and denials may be about others: attach, but claim nothing.
    claims = status in ('event', 'hypothetical') and not draft.get('reported_content') and not data.get('source_groups')
    people = {c['name']: c for c in project.get('characters') or []
              if (c.get('references') or {}).get('portrait') and not is_nonhuman_character(c)
              and c.get('identity_scope') not in ('group', 'collective')}
    here = set(data.get('characters') or [])
    elsewhere = {n for key in ('mentioned_characters', 'depicted_people', 'offscreen_characters', 'voice_only_characters')
                 for n in data.get(key) or []} | set(decided.get('absent') or [])
    index = _episode(data)
    episodes = _episodes(project)
    present = [n for n in _scene_people(episodes, index, people) if n not in here | elsewhere]
    if not present and not here:
        return []
    place = _place(data)
    # The cashier named in the next scene already sits at the same checkout.
    near_scenes = [index - 1, index, index + 1] if type(index) is int else []
    around = [n for i in near_scenes if i != index and 1 <= i <= len(episodes) and _place(episodes[i - 1]) == place
              for n in _present(episodes, i, people) if n not in here | elsewhere and n not in present]
    around = list(dict.fromkeys(around))
    gaps = {n: [] for n in present + around}
    frames = [s for s in scenes if _episode(s['data']) == index]
    for other in scenes:
        if other['position'] != scene['position'] and _place(other['data']) == place and _episode(other['data']) in near_scenes:
            for name in set(other['data'].get('characters') or []) & gaps.keys():
                gaps[name].append(abs(other['position'] - scene['position']))
    result = []
    if not here:
        # The hero carries a scene; otherwise the person met closest to this frame.
        lead = min(present, key=lambda n: (people[n].get('role') != 'protagonist', min(gaps[n], default=10**6), present.index(n)))
        # A frame may hold half a sentence: its subject is in the other half.
        text = (draft.get('sentence_source') or {}).get('quote') or data.get('source_quote') or data.get('beat') or ''
        result.append((people[lead], claims and _certain(text, lead, present, people, gaps, frames)))
        present.remove(lead)
    near = NEAR_NAMED if here else NEAR
    support = [n for n in present + around if min(gaps[n], default=near + 1) <= near]
    if support:
        # One is enough: the person met most often around here.
        best = max(support, key=lambda n: (sum(gap <= near for gap in gaps[n]), -min(gaps[n])))
        result.append((people[best], False))
    return result
