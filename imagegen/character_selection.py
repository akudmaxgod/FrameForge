"""Derived reference selection; the complete character registry stays intact."""
import copy
import json


def _aliases(character):
    value = character.get('aliases') or []
    return json.loads(value) if isinstance(value, str) else value


def resolve_links(scene, characters, *, names_only=False):
    """Resolve IDs before labels, rejecting ambiguous labels instead of guessing."""
    from .entity_identity import labels as identity_labels
    identities, labels, diagnostic_aliases = {}, {}, {}
    for index, character in enumerate(characters):
        for token in _aliases(character):
            diagnostic_aliases.setdefault(str(token).strip().casefold(),set()).add(index)
        for token in (character.get('id'), character.get('cast_id')):
            if token:
                identities.setdefault(str(token), set()).add(index)
        for token in identity_labels(character):
            if token:
                labels.setdefault(str(token).strip().casefold(), set()).add(index)
    selected, issues = [], []
    tokens = ([] if names_only else list(scene.get('character_ids') or [])) + list(scene.get('characters') or [])
    for token in tokens:
        matches = identities.get(str(token)) or labels.get(str(token).strip().casefold(), set())
        if len(matches) != 1:
            matches = _settle(str(token), matches, characters, labels)
        if len(matches) == 1:
            index = next(iter(matches))
            if index not in selected:
                selected.append(index)
        else:
            ambiguous=bool(matches) or len(diagnostic_aliases.get(str(token).strip().casefold(),set()))>1
            issues.append({'code': 'ambiguous_character_link' if ambiguous else 'unknown_character_link',
                           'message': f'Неоднозначная или неизвестная ссылка на персонажа: {token}',
                           'details': {'token': str(token)}})
    result = dict(scene)
    result['characters'] = [characters[i].get('name') or characters[i].get('canonical_name') for i in selected]
    result['character_ids'] = [characters[i].get('cast_id') or characters[i].get('id') for i in selected]
    return result, issues


def _primary(character):
    return str(character.get('canonical_name') or character.get('name') or '').strip().casefold()


def _settle(token, matches, characters, labels):
    """Pick one character for a label the registry does not match exactly once.

    A blocked frame costs the whole run, so a name is settled whenever the
    choice is clear: the one whose own name it is, duplicates of one person,
    or the single person whose name holds all the words of the label.
    """
    key = token.strip().casefold()
    if matches:
        own = {i for i in matches if _primary(characters[i]) == key}
        if len(own) == 1:
            return own
        pool = own or set(matches)
        if len({_primary(characters[i]) for i in pool}) == 1:
            return {min(pool)}  # the analysis listed one person twice
        return set(matches)
    words = set(key.replace('-', ' ').split())
    if not words:
        return set()
    found = set()
    for label, indexes in labels.items():
        have = set(label.replace('-', ' ').split())
        if words <= have or (len(have) > 1 and have <= words):
            found |= indexes
        elif have <= words:  # "Сириус Блэк" for a person registered just as "Сириус"
            found |= {i for i in indexes if _primary(characters[i]) == label}
    people = {_primary(characters[i]) for i in found}
    return {min(found)} if found and len(people) == 1 else set()


def project_selection(project, *, episode=None):
    from .domain import resolve_scene_presence_contract, DomainError
    from .generation_scene import normalize
    from .mode_policy import allows, optional_places
    from .subject_policy import enrich, requires_portrait
    characters = enrich(project.get('characters', []), project.get('cast_bible'))
    # The resolver accepts both persistence representations. Its outputs use cast IDs.
    usage = {c['id']: {'scene_ids': [], 'scene_revisions': []} for c in characters}
    previous, events, issues = None, {}, []
    scene_locations, scene_props = set(), set()
    for scene in project.get('scenes', []):
        try:
            data = normalize(project, copy.deepcopy(scene.get('data', scene)), project.get('locations', []))
        except DomainError as error:
            # Invalid source content must remain inspectable in detail/preflight.
            issues.append({'code': 'invalid_character_source', 'message': str(error), 'scene_id': scene.get('id')})
            continue
        event = data.get('event_id')
        if event:
            events.setdefault(event, data)
        facts = (episode or {}).get(scene.get('id'))
        if facts and not scene.get('edited_location') and not any(data.get(k) for k in ('manual_prompt','composition','audit_visual_direction')):
            if facts.get('place'):
                scene_locations.add(facts['place'][0])
        else:
            scene_locations.update(data.get(key) for key in ('location_id', 'location_ref', 'location') if data.get(key))
            scene_locations.update(data.get('draft_location_references', ()))
        for prop in data.get('props') or []:
            if isinstance(prop, dict) and prop.get('visible', True) and prop.get('state') != 'absent' and prop.get('name'):
                scene_props.add(prop['name'])
        contract = resolve_scene_presence_contract(data, characters, project.get('locations', []),
            story=project.get('story', ''), previous_contract=previous,
            parent_event=events.get(event), scene_index=scene.get('position'))
        previous = contract
        issues.extend({**e, 'scene_id': scene.get('id')} for e in contract['semantic_errors'])
        visible = set(contract['visible_character_ids'])
        for c in characters:
            if (c.get('cast_id') or c['id']) in visible or c['id'] in visible:
                usage[c['id']]['scene_ids'].append(scene.get('id'))
                usage[c['id']]['scene_revisions'].append(scene.get('current_revision'))
    selected = [c['id'] for c in characters if usage[c['id']]['scene_ids'] and requires_portrait(c) and allows(project, 'character')]
    requirements = []
    for kind, resources in [('character', characters), ('location', project.get('locations', [])), ('prop', project.get('props', []))]:
        if not allows(project, kind) or kind == 'location' and optional_places(project):
            continue
        for resource in resources:
            if kind == 'character' and resource['id'] not in selected:
                continue
            if kind == 'prop':
                from .domain import prop_is_story
                if not prop_is_story(resource):
                    continue
            key = {'character': 'portrait', 'location': 'environment', 'prop': 'prop'}[kind]
            refs = resource.get('references') or json.loads(resource.get('references_json') or '{}')
            requirements.append({'id': resource['id'], 'kind': kind, 'name': resource['name'],
                                 'ready': bool(resource.get('locked') and refs.get(key))})
    flow_requirements = [
        row for row in requirements if row['kind'] == 'character'
        or row['kind'] == 'location' and (row['id'] in scene_locations or row['name'] in scene_locations)
        or row['kind'] == 'prop' and row['name'] in scene_props
    ]
    return {'character_reference_ids': selected, 'character_usage': usage,
            'character_selection_issues': issues, 'reference_requirements': requirements,
            'flow_reference_requirements': flow_requirements}
