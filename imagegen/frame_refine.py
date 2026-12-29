"""Decide again who and where is in the frames of a finished project.

The portraits, the locked places and the ready pictures stay. Only frames that
have no picture yet, none on its way and no manual edit are changed. It happens by
itself: a project begun with an earlier version of the step gets the new one when
Mirage starts. Projects made before the step existed are left as they are.
"""
import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone

from .db import dump, now
from .domain import DomainError
from .old_look import drawn_before

FIELDS = ('characters', 'character_ids', 'cast', 'mentioned_characters', 'depicted_people', 'offscreen_characters',
          'voice_only_characters', 'episodic_people', 'background_roles', 'visible_people', 'raw_visible_people',
          'population_count_basis', 'population_policy', 'wardrobe', 'frame_cast', 'time', 'location', 'location_ref', 'location_id',
          'source_subjects', 'source_animals', 'source_groups')
_busy, _guard = set(), threading.Lock()


def outdated(service):
    """Projects in work whose people were decided by an earlier version of the step."""
    from .script_analysis.frame_cast import VERSION
    found = []
    # In work: the portraits are confirmed, or the breakdown is so new that they are still being made.
    recent = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    for row in service.db.all('''SELECT p.id, p.analysis_metadata AS metadata FROM projects p
            WHERE (p.created_at>? OR EXISTS(SELECT 1 FROM characters c WHERE c.project_id=p.id AND c.locked=1))
              AND EXISTS(SELECT 1 FROM scenes s WHERE s.project_id=p.id AND s.active_generation_id IS NULL)''', (recent,)):
        metadata = json.loads(row['metadata'] or '{}')
        version = ((metadata.get('diagnostics') or {}).get('frame_cast') or {}).get('version')
        if version and version != VERSION:
            found.append(((metadata.get('deepseek_usage') or {}).get('cost_usd') or 0, row['id']))
    # The one with the most money left first: the other copies of the same story take its answers for free.
    return [project_id for _, project_id in sorted(found)]


def refine_started(service, *, client=None):
    if not service.settings().get('analysis_frame_cast'):
        return
    for project_id in outdated(service):
        try:
            done = refine(service, project_id, client=client)
            logging.info('frames_refined project=%s changed=%s kept=%s cost_usd=%s', project_id, done['changed'], done['kept'], done['cost_usd'])
        except Exception as error:      # the project stays as it was; the next start tries again
            logging.warning('frames_not_refined project=%s reason=%s', project_id, error)


def refine(service, project_id, *, client=None):
    with _guard:
        if project_id in _busy:
            raise DomainError('Этот проект уже уточняется. Подождите.', 409)
        _busy.add(project_id)
    try:
        return _refine(service, project_id, client)
    finally:
        with _guard:
            _busy.discard(project_id)


def restore_lines(service, project_id):
    """Bring back what an earlier run of this step has emptied. Free: every former state of a frame is still stored."""
    restored = 0
    with service.db.transaction() as connection:
        rows = connection.execute('''SELECT s.id, s.current_revision, r.data FROM scenes s
            JOIN scene_revisions r ON r.scene_id=s.id AND r.revision=s.current_revision
            WHERE s.project_id=? AND s.active_generation_id IS NULL
              AND NOT EXISTS(SELECT 1 FROM generations g WHERE g.scene_id=s.id AND g.state NOT IN ('failed','cancelled'))''', (project_id,)).fetchall()
        for row in rows:
            data = json.loads(row['data'])
            cast = data.get('frame_cast') or {}
            if cast.get('show') or cast.get('refined') != row['current_revision']:      # it has a line, or the user edited it
                continue
            for former in connection.execute('SELECT data FROM scene_revisions WHERE scene_id=? AND revision<? ORDER BY revision DESC', (row['id'], row['current_revision'])).fetchall():
                old = json.loads(former['data'])
                if old.get('source_quote') == data.get('source_quote') and (old.get('frame_cast') or {}).get('show'):
                    revision = row['current_revision'] + 1
                    back = {k: old[k] for k in FIELDS if k in old}
                    back['frame_cast'] = {**back['frame_cast'], 'refined': revision}
                    connection.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (row['id'], revision, dump({**data, **back}), now()))
                    connection.execute('UPDATE scenes SET current_revision=? WHERE id=?', (revision, row['id']))
                    restored += 1
                    break
        if restored:
            connection.execute('UPDATE projects SET version=version+1 WHERE id=?', (project_id,))
            service.db.event(connection, project_id, 'frames_restored', {'restored': restored})
    return restored


def _close_opened(service, scenes):
    """An earlier version moved some frames out of their scene: the question is asked again from where they stood before."""
    from .script_analysis.frame_cast import START_KNOWN
    for scene in scenes:
        cast = scene['data'].get('frame_cast') or {}
        if not cast.get('opened') or cast.get('version') in START_KNOWN:
            continue
        for row in service.db.all('SELECT data FROM scene_revisions WHERE scene_id=? ORDER BY revision DESC', (scene['id'],)):
            old = json.loads(row['data'])
            if old.get('frame_cast') and not old['frame_cast'].get('opened'):
                scene['data'].update({k: old.get(k) for k in ('location', 'location_ref', 'location_id')})
                scene['data']['frame_cast'] = {**{k: v for k, v in cast.items() if k != 'opened'}, 'era': old['frame_cast'].get('era', '')}
                break


def _remembered(service, scenes):
    """{position: frame_cast} with the last line for the artist each frame had: an earlier run may have lost it."""
    found = {}
    for number, scene in enumerate(scenes, 1):
        rows = [scene['data']]
        if not (scene['data'].get('frame_cast') or {}).get('show'):
            rows += [json.loads(r['data']) for r in service.db.all('SELECT data FROM scene_revisions WHERE scene_id=? ORDER BY revision DESC', (scene['id'],))]
        for data in rows:
            if data.get('source_quote') == scene['data'].get('source_quote') and (data.get('frame_cast') or {}).get('show'):
                found[number] = data['frame_cast']
                break
    return found


def _paid_elsewhere(service, project_id, scenes):
    """What other projects with the same story have already paid for: ({frame: line}, {'eras': {frame: era}, 'prologue': {frame: (people, looks)}})."""
    from .script_analysis.frame_cast import PROLOGUE_KNOWN, TIME_KNOWN, _turns
    plain = lambda text: ' '.join(str(text or '').split())
    quotes = {n: quote for n, s in enumerate(scenes, 1) if (quote := plain(s['data'].get('source_quote')))}
    empty = [n for n in quotes if not (scenes[n - 1]['data'].get('frame_cast') or {}).get('show')]
    lines, shared = {}, {'eras': {}, 'prologue': {}}
    for row in service.db.all('SELECT id, story, analysis_metadata AS metadata FROM projects WHERE id<>? ORDER BY created_at DESC', (project_id,)):
        story = plain(row['story'])
        if not quotes or sum(quote in story for quote in quotes.values()) < .8 * len(quotes):
            continue
        version = ((json.loads(row['metadata'] or '{}').get('diagnostics') or {}).get('frame_cast') or {}).get('version')
        there = {}
        for scene in service.db.all('''SELECT r.data FROM scenes s JOIN scene_revisions r ON r.scene_id=s.id AND r.revision=s.current_revision
                WHERE s.project_id=? ORDER BY s.position''', (row['id'],)):
            data = json.loads(scene['data'])
            if data.get('frame_cast'):
                there.setdefault(plain(data.get('source_quote')), data)
        same = {n: there[quote] for n, quote in quotes.items() if quote in there}
        for n in empty:
            if n in same and (line := same[n]['frame_cast'].get('show')):
                lines.setdefault(n, line)
        if version in TIME_KNOWN:
            eras = {n: data['frame_cast']['era'] for n, data in same.items() if data['frame_cast'].get('era')}
            shared['eras'] = max(shared['eras'], eras, key=_turns)
        if version in PROLOGUE_KNOWN and not shared['prologue']:
            shared['prologue'] = {n: (data.get('characters') or [], data['frame_cast'].get('looks') or {}) for n, data in same.items() if data['frame_cast'].get('named')}
    return lines, shared


def _refine(service, project_id, client):
    from .script_analysis.cache import DiskCache
    from .script_analysis.frame_cast import SIGN, assign, _OLD as OLD
    from .subject_policy import enrich
    restore_lines(service, project_id)
    detail = service.detail(project_id, for_prompts=True)
    metadata = detail.get('analysis_metadata') or {}
    if isinstance(metadata, str):
        metadata = json.loads(metadata)
    diagnostics = metadata.get('diagnostics') or {}
    if metadata.get('analyzer_version') != 'deepseek' or not (diagnostics.get('storyboard') or {}).get('semantic_episodes'):
        raise DomainError('Уточнить можно только проект с разбором DeepSeek.', 409)
    # The ids of the project itself, not those the model once gave.
    people = [{**c, 'cast_id': None} for c in enrich(detail['characters'], detail.get('cast_bible'))]
    scenes = sorted(detail['scenes'], key=lambda s: s['position'])
    _close_opened(service, scenes)
    analysis = {'analyzer_version': 'deepseek', 'characters': people, 'locations': detail.get('locations') or [],
                'scenes': [s['data'] for s in scenes], 'deepseek_usage': metadata.get('deepseek_usage') or {},
                'diagnostics': {'storyboard': diagnostics['storyboard'], 'cost_usd': diagnostics.get('cost_usd')}}
    remembered = _remembered(service, scenes)
    settings = service.settings()
    offered, shared = _paid_elsewhere(service, project_id, scenes)
    result = assign(analysis, detail.get('story') or '', client=client, known={n: c['show'] for n, c in remembered.items()}, previous=diagnostics.get('frame_cast'), offered=offered, shared=shared, cache=DiskCache.for_data(service.root),
                    api_key=settings.get('deepseek_api_key') or os.environ.get('DEEPSEEK_API_KEY'))
    done = result['diagnostics']['frame_cast']
    if not done['frames']:
        raise DomainError('DeepSeek не ответил: ' + (done['errors'][0] if done['errors'] else 'потолок цены разбора исчерпан.'), 502)
    lines = sum(bool((s.get('frame_cast') or {}).get('show')) for s in result['scenes'])
    if lines < .9 * len(remembered):
        raise DomainError(f'Уточнение потеряло описания кадров ({lines} из {len(remembered)}), проект оставлен как был.', 409)
    for number, cast in remembered.items():
        new = result['scenes'][number - 1].get('frame_cast')
        # A continued run already started from the kept looks: one it has ended must not come back.
        for key in (('things', 'era') if done.get('topped_up') else ('things', 'looks', 'era')) if new else ():
            new[key] = new.get(key) or cast.get(key) or new.get(key)
    changed = kept = 0
    with service.db.transaction() as connection:
        for scene, new in zip(scenes, result['scenes']):
            row = connection.execute('''SELECT s.current_revision, s.active_generation_id, r.data,
                EXISTS(SELECT 1 FROM generations g WHERE g.scene_id=s.id AND g.state NOT IN ('failed','cancelled')) AS busy,
                EXISTS(SELECT 1 FROM generations g WHERE g.scene_id=s.id AND g.state NOT IN ('failed','cancelled','succeeded')) AS drawing
                FROM scenes s JOIN scene_revisions r ON r.scene_id=s.id AND r.revision=s.current_revision WHERE s.id=?''', (scene['id'],)).fetchone()
            if not row or not new.get('frame_cast'):
                continue
            old = json.loads(row['data'])
            update = {k: new[k] for k in FIELDS if k in new}
            if all(old.get(k) == v for k, v in update.items() if k != 'frame_cast') and all((old.get('frame_cast') or {}).get(k) == new['frame_cast'].get(k) for k in ('show', 'when', 'others', 'around', 'things', 'looks', 'era')):
                continue
            refined = (old.get('frame_cast') or {}).get('refined')
            # A ready picture is kept, except when it shows another person or place than the story speaks of, or an emblem as a real thing.
            cast, was = new['frame_cast'], old.get('frame_cast') or {}
            signs = lambda things: {k for k, v in (things or {}).items() if v.startswith(SIGN)}
            wrong = not row['drawing'] and (cast.get('late') and old.get('characters') != new.get('characters') or cast.get('named') and (old.get('characters'), was.get('show')) != (new.get('characters'), cast.get('show'))
                                            or (cast.get('opened') or was.get('opened')) and (old.get('location'), was.get('era')) != (new.get('location'), cast.get('era'))
                                            or signs(cast.get('things')) - signs(was.get('things'))
                                            # A child where a grown woman stands, or the other way round.
                                            or any(re.search(r'\bлет\b', look) and look != (was.get('looks') or {}).get(name) and not (OLD.search(look) and OLD.search(was.get('show') or '')) for name, look in (cast.get('looks') or {}).items())
                                            or set(old.get('characters') or []) != set(new.get('characters') or [])
                                            # Drawn in the former look, it has to be drawn anew anyway: then with the right people.
                                            or (old.get('characters'), was.get('looks') or {}) != (new.get('characters'), cast.get('looks') or {}) and drawn_before(connection, scene['id']))
            if (row['active_generation_id'] or row['busy']) and not wrong or row['current_revision'] != scene['current_revision'] \
                    or row['current_revision'] > 1 and refined != row['current_revision']:
                kept += 1
                continue
            revision = row['current_revision'] + 1
            update['frame_cast'] = {**update['frame_cast'], 'refined': revision}
            connection.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (scene['id'], revision, dump({**old, **update}), now()))
            connection.execute('UPDATE scenes SET current_revision=? WHERE id=?', (revision, scene['id']))
            changed += 1
        metadata['deepseek_usage'] = result['deepseek_usage']
        notes = [w for w in diagnostics.get('warnings') or [] if not str(w).startswith(('Проверьте, кто виден', 'Кто виден, не уточнено'))]
        metadata['diagnostics'] = {**diagnostics, 'frame_cast': done, 'warnings': [*notes, *(result['diagnostics'].get('warnings') or [])]}
        connection.execute('UPDATE projects SET analysis_metadata=?,version=version+1 WHERE id=?', (dump(metadata), project_id))
        service.db.event(connection, project_id, 'frames_refined', {'changed': changed, 'kept': kept})
    return {'changed': changed, 'kept': kept, 'cost_usd': done['usage']['cost_usd'], 'corrected': done['corrected']}
