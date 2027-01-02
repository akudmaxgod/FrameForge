"""Shares, places and pace: arithmetic over the answers for single frames."""
from collections import Counter

from .abilities import NO, ability

EMPTY = 'пусто'
MIN_SHARE = 3          # per cent: a rarer thing is an accident, unless it repeats in several videos
TAKE_SHARE = 5
MAX_PLACES = 12


def runs(video, fits):
    """Consecutive frames with the technique: [(first, last)]."""
    result = []
    for n, frame in enumerate(video['frames']):
        if frame and fits(frame):
            if result and result[-1][1] == n - 1:
                result[-1][1] = n
            else:
                result.append([n, n])
    return result


def techniques(videos):
    """videos: [{id, times, frames: [answer or None]}] -> techniques, the most noticeable first."""
    seen = [f for video in videos for f in video['frames'] if f and f['base'] != EMPTY]
    if not seen:
        return []
    names = [('base', name) for name in Counter(f['base'] for f in seen)] + [
        ('over', name) for name in Counter(name for f in seen for name in f['over'])]
    result = []
    for kind, name in names:
        fits = (lambda f: f['base'] == name) if kind == 'base' else (lambda f: name in f['over'])
        share = round(100 * sum(map(fits, seen)) / len(seen))
        found = [(video, runs(video, fits)) for video in videos]
        present = sum(bool(items) for _, items in found)
        if share < MIN_SHARE and present < 2:
            continue
        # The longest stretch is the clearest example; every video gives its places in turn.
        places = [{'video': video['id'], 'frame': (first + last) // 2, 'time': video['times'][first], 'length': last - first + 1}
                  for video, items in found for first, last in items]
        best = max(places, key=lambda place: place['length'])
        others = [place for place in places if place is not best]
        places = [best, *others[::max(1, -(-len(others) // (MAX_PLACES - 1)))]][:MAX_PLACES]
        info = ability(kind, name)
        result.append({'kind': kind, 'name': name, 'share': share, 'videos': present, 'places': places, **info,
                       'take': info['status'] != NO and share >= TAKE_SHARE})
    return sorted(result, key=lambda item: (item['kind'] != 'base', -item['share']))


def pace(videos):
    """Seconds one picture stays. Frames are seconds apart, so quicker cuts are not seen: this is an upper bound."""
    seconds = sum(video['duration'] for video in videos)
    pictures = sum(video['scenes'] for video in videos)
    return round(seconds / pictures) if pictures else None


def usual(videos, field):
    values = Counter(f[field] for video in videos for f in video['frames'] if f and f['base'] != EMPTY and f[field])
    total = sum(values.values())
    return [{'name': name, 'share': round(100 * n / total)} for name, n in values.most_common(3)]


def ai_share(videos):
    """Per cent of frames that look made by a neural network; None when Google was unsure about most of them."""
    seen = [f.get('ai') for video in videos for f in video['frames'] if f and f['base'] != EMPTY]
    sure = [value for value in seen if value is not None]
    return round(100 * sum(sure) / len(sure)) if sure and len(sure) * 2 >= len(seen) else None


def agreement(first, second):
    """Per cent of frames named alike when the same sheet is asked about twice; None when there is nothing to compare."""
    both = [n for n in first if n in second]
    return round(100 * sum(first[n]['base'] == second[n]['base'] for n in both) / len(both)) if both else None
