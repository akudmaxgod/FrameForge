"""Source-bound direct speech detection."""
import re


def _inside_paired_quote(story, position, opening, closing):
    """Return whether *position* is inside the nearest still-open quote pair."""
    return story.rfind(opening, 0, position) > story.rfind(closing, 0, position)


def _inside_symmetric_quote(story, position, quote='"'):
    """Recognize straight symmetric quotes, honoring escaped quote characters."""
    count = 0
    escaped = False
    for char in story[:position]:
        if char == "\\" and not escaped:
            escaped = True
            continue
        if char == quote and not escaped:
            count += 1
        escaped = False
    return count % 2 == 1


def inside_direct_speech(story, position):
    """Recognize Russian prose, typographic and screenplay direct speech."""
    paired = (("«", "»"), ("“", "”"), ("„", "“"), ("‘", "’"))
    if any(_inside_paired_quote(story, position, left, right) for left, right in paired):
        return True
    if _inside_symmetric_quote(story, position):
        return True
    return _inside_screenplay_speech(story, position)


def _inside_screenplay_speech(story, position):
    """Recognize an unquoted screenplay speech or dialogue line introduced by a dash or speaker heading."""
    prefix = story[:position]
    last_line = prefix.split("\n")[-1]
    if re.match(r"\s*[—–-]\s*", last_line):
        return True
    # Prose dialogue may begin after a completed narration sentence on the same
    # physical line: ``Он остановился. — Я вернусь``.
    boundary = max(prefix.rfind(mark) for mark in (".", "!", "?", "\n"))
    if re.match(r"\s*[—–-]\s*", prefix[boundary + 1:]):
        return True
    paragraph = re.split(r"\n\s*\n", prefix)[-1]
    if re.match(r"\s*[—–-]\s*", paragraph):
        return True
    if re.search(
        r"(?:^|\n)\s*[А-ЯЁ][А-ЯЁ -]{1,40}\s*\n(?:\s*\([^\n)]*\)\s*\n)?\s*$",
        prefix,
    ):
        return True
    blocks = [block.strip() for block in re.split(r"\n\s*\n", prefix) if block.strip()]
    # The current block contains the speech before the pronoun. The preceding
    # one or two blocks contain the speaker heading and, optionally, a cue.
    for block in blocks[-3:-1]:
        if re.fullmatch(r"[А-ЯЁ][А-ЯЁ -]{1,40}", block):
            return True
    return False
