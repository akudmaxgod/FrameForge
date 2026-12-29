"""The readable rows of a spoiled answer about the frames.

One quotation mark inside a line, or an answer cut off in the middle, used to lose
sixty frames that were paid for. The rows are simple, so the good ones can be read
one by one; the step itself checks each and asks again only for what is missing.
"""
import re

_KEY = re.compile(r'"([faoble])"\s*:')
_END = r'\s*\](?=\s*(?:[,\]}]|$))'
_SEEN = re.compile(r'\[\s*(\d+)\s*,\s*\[([\d,\s]*)\]\s*(?:,\s*"([^"\[\]]*)"\s*)?\]')
_TEXT = re.compile(r'\[\s*(\d+)\s*,\s*"([^\n]*?)"' + _END)
_LOOK = re.compile(r'\[\s*(\d+)\s*,\s*(\d+)\s*,\s*"([^\n]*?)"' + _END)
_THING = re.compile(r'\[\s*"([^"\n]*)"\s*,\s*"([^\n]*?)"' + _END)


def _clean(text):
    return text.replace('\\"', '"').replace('\\n', ' ').strip()


def frame_rows(raw, *, cut_off=False):
    """The answer as a dictionary, or None when even the people cannot be read."""
    marks = list(_KEY.finditer(raw or ''))
    result = {'f': [], 'a': [], 'o': [], 'b': [], 'l': [], 'e': ''}
    for i, mark in enumerate(marks):
        part, key = raw[mark.end():marks[i + 1].start() if i + 1 < len(marks) else len(raw)], mark[1]
        if key == 'f':
            result['f'] += [[int(n), [int(v) for v in re.findall(r'\d+', seen)], *([marked] if marked else [])] for n, seen, marked in _SEEN.findall(part)]
        elif key == 'a':
            result['a'] += [[int(n), _clean(text)] for n, text in _TEXT.findall(part)]
        elif key == 'l':
            result['l'] += [[int(n), int(person), _clean(text)] for n, person, text in _LOOK.findall(part)]
        elif key == 'o':
            result['o'] += [[_clean(name), _clean(look)] for name, look in _THING.findall(part)]
        elif key == 'b':
            result['b'] += [int(v) for v in re.findall(r'\d+', part)]
        elif rows := _TEXT.findall(part):
            result['e'] = [[int(n), _clean(text)] for n, text in rows]
        elif line := re.match(r'\s*"([^"\n]*)"', part):
            result['e'] = line[1]
    keys = [mark[1] for mark in marks]
    # Changes hold until the next one: a list of people cut off in the middle would be wrong for the rest.
    if cut_off and (not keys or keys[-1] == 'f') or not (result['f'] or result['a'] or result['e']):
        return None
    return result
