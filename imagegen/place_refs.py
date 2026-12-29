"""One picture of every main place, ordered by Mirage itself.

Flow keeps a place between frames only when its picture is attached. Without it
every group of frames got a new shop. The bridge draws the wanted places before
the frames, the upload confirms them, and every frame of the place gets that
picture. Nothing is stored: the list follows from the frames themselves.
"""
import re
from collections import Counter

from .mode_policy import allows, draws_places, optional_places

# A whole town is not one spot. Its picture is a far panorama, and people put into it came out as giants.
_TOWN = re.compile(r'(?:\w+\s+)?(?:город\w*|столица|мегаполис|страна|государство|регион|область|край|(?:\w+\s+)?район|city|town|capital|country|region|district)(?!\w)', re.I)
FRAMES = 3          # a place seen once or twice needs no picture of its own
PLACES = 12


def is_town(location):
    return bool(_TOWN.match(' '.join(str(location.get('description') or '').split())))


def wanted(project):
    """Ids of the places without a picture that several frames share."""
    if not optional_places(project) or not draws_places(project) or not allows(project, 'location'):
        return set()
    names = {l['name']: l['id'] for l in project.get('locations') or [] if not is_town(l)}
    ids = set(names.values())
    total, waiting = Counter(), set()
    for scene in project.get('scenes') or []:
        data = scene.get('data') or {}
        place = names.get(data.get('location_ref')) or (data.get('location_id') if data.get('location_id') in ids else None)
        if place:
            total[place] += 1
            if not scene.get('active_generation_id'):
                waiting.add(place)
    locked = {l['id'] for l in project.get('locations') or [] if l.get('locked')}
    main = [place for place, count in total.most_common(PLACES) if count >= FRAMES]
    return {place for place in main if place in waiting and place not in locked}
