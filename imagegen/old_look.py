"""Ready frames drawn before the look of a style changed.

One film has one look, so a project in work gets them marked by itself when Mirage starts.
Nothing is drawn until the user starts the scenes, and the old picture stays in place until
the new one comes. A film with every frame ready is left as it is.
"""
import json
import logging

from .db import dump, now
from .visual_style import SURVIVAL_FORMER, SURVIVAL_PREFIX, is_survival_style

LOOK = 'survival-game'


def drawn_before(connection, scene_id):
    """Is the chosen picture of this frame from the time when the style was a film still?"""
    row = connection.execute('''SELECT g.snapshot FROM scenes s JOIN projects p ON p.id=s.project_id
        JOIN generations g ON g.id=s.active_generation_id WHERE s.id=?''', (scene_id,)).fetchone()
    snapshot = json.loads(row['snapshot'] or '{}') if row else {}
    if snapshot.get('own_frame'):
        return False       # the user's own picture is never redrawn by itself
    prompt = str(snapshot.get('prompt') or '')
    return SURVIVAL_FORMER in prompt and SURVIVAL_PREFIX not in prompt


def redraw(service, project_id):
    """Mark every such frame; those being drawn right now are left to finish."""
    marked = 0
    with service.db.transaction() as connection:
        for scene in connection.execute('''SELECT s.id, s.current_revision, r.data FROM scenes s
                JOIN scene_revisions r ON r.scene_id=s.id AND r.revision=s.current_revision
                WHERE s.project_id=? AND s.active_generation_id IS NOT NULL
                  AND NOT EXISTS(SELECT 1 FROM generations g WHERE g.scene_id=s.id AND g.state NOT IN ('failed','cancelled','succeeded'))
                ORDER BY s.position''', (project_id,)).fetchall():
            data = json.loads(scene['data'])
            if data.get('look') == LOOK or not drawn_before(connection, scene['id']):
                continue
            revision = scene['current_revision'] + 1
            cast = data.get('frame_cast')
            if cast and (scene['current_revision'] == 1 or cast.get('refined') == scene['current_revision']):
                data['frame_cast'] = {**cast, 'refined': revision}      # not an edit by hand
            connection.execute('INSERT INTO scene_revisions VALUES(?,?,?,?)', (scene['id'], revision, dump({**data, 'look': LOOK}), now()))
            connection.execute('UPDATE scenes SET current_revision=? WHERE id=?', (revision, scene['id']))
            marked += 1
        if marked:
            connection.execute('UPDATE projects SET version=version+1 WHERE id=?', (project_id,))
            service.db.event(connection, project_id, 'look_redraw', {'marked': marked})
    return marked


def redraw_started(service):
    for row in service.db.all('''SELECT p.id, p.style FROM projects p WHERE EXISTS(
            SELECT 1 FROM scenes s WHERE s.project_id=p.id AND s.active_generation_id IS NULL)'''):
        if is_survival_style(row['style']):
            try:
                redraw(service, row['id'])
            except Exception:
                logging.exception('Старые кадры не помечены')
