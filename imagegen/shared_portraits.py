"""A second breakdown of the same story takes the portraits already chosen in the first one.

A portrait costs a Flow generation and the user's time to choose it. The heroes of one story in one
style are the same people, so a repeated breakdown must not have them drawn again.
"""
import json
import logging


def _plain(text):
    return ' '.join(str(text or '').split())


def _name(character):
    return _plain(character['canonical_name'] or character['name']).casefold()


def borrow(service, project_id):
    """Give every hero without a portrait the one locked in the newest project with the same story and style."""
    project = service.project(project_id)
    story = _plain(project['story'])
    waiting, names = {}, []
    for character in service.db.all('SELECT * FROM characters WHERE project_id=?', (project_id,)):
        names.append(_name(character))
        # A portrait that is ready or on its way is the user's own choice in this project.
        if not character['locked'] and not service.db.one('''SELECT id FROM generations WHERE character_id=?
                AND purpose='casting' AND state NOT IN ('failed','cancelled') LIMIT 1''', (character['id'],)):
            waiting[_name(character)] = character
    waiting = {name: c for name, c in waiting.items() if name and names.count(name) == 1}
    if not story or not waiting:
        return 0
    done = 0
    for other in service.db.all('SELECT id, story FROM projects WHERE id<>? AND style=? ORDER BY created_at DESC',
                                (project_id, project['style'])):
        if _plain(other['story']) != story:
            continue
        for source in service.db.all('SELECT * FROM characters WHERE project_id=? AND locked=1', (other['id'],)):
            target = waiting.get(_name(source))
            portrait = json.loads(source['references_json'] or '{}').get('portrait')
            if not target or not portrait:
                continue
            try:
                picture = (service.root / service.asset(portrait)['path']).read_bytes()
                ready = service.upload_character_portrait(target['id'], picture, lock=True)
                if not ready['locked']:     # the user has already confirmed this very picture
                    service.lock(target['id'], {'portrait': ready['asset_id']}, target['revision'],
                                 {'one_person_confirmed': True})
            except Exception as error:      # this hero is drawn as usual
                logging.warning('portrait_not_borrowed project=%s reason=%s', project_id, error)
                continue
            waiting.pop(_name(source))
            done += 1
        if not waiting:
            break
    if done:
        logging.info('portraits_borrowed project=%s count=%s', project_id, done)
    return done


def borrow_started(service):
    """At the start: the breakdowns made before this step existed."""
    for row in service.db.all('''SELECT p.id FROM projects p WHERE EXISTS(SELECT 1 FROM characters c WHERE c.project_id=p.id)
            AND NOT EXISTS(SELECT 1 FROM characters c WHERE c.project_id=p.id AND c.locked=1)'''):
        try:
            borrow(service, row['id'])
        except Exception as error:
            logging.warning('portraits_not_borrowed project=%s reason=%s', row['id'], error)
