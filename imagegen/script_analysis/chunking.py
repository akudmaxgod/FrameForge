"""Split a long script into fragments for the scene pass. Model-free and genre-independent."""
import re

# Scripts up to this size use the ordinary two-request analysis (cheapest: the script prefix is cached).
CHUNK_THRESHOLD = 60_000
CHUNK_TARGET = 35_000  # large fragments keep the number of paid requests low
MAX_CHUNKS = 8

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def _pieces(text: str, limit: int) -> list[str]:
    """Paragraphs; an oversized paragraph is cut at sentence ends, then hard-cut as a last resort."""
    out: list[str] = []
    for paragraph in re.split(r"(?<=\n)\s*\n", text):
        if len(paragraph) <= limit:
            out.append(paragraph)
            continue
        current = ""
        for sentence in _SENTENCE_END.split(paragraph):
            while len(sentence) > limit:
                if current:
                    out.append(current)
                    current = ""
                out.append(sentence[:limit])
                sentence = sentence[limit:]
            if current and len(current) + len(sentence) + 1 > limit:
                out.append(current)
                current = ""
            current = f"{current} {sentence}".strip() if current else sentence
        if current:
            out.append(current)
    return out


def split_script(script: str, target: int = CHUNK_TARGET) -> list[str]:
    """Fragments of about `target` characters that together contain the whole text, in order."""
    if len(script) <= target:
        return [script]
    # Never produce more than MAX_CHUNKS fragments: grow the target for very long texts.
    target = max(target, -(-len(script) // MAX_CHUNKS) + 2_000)
    chunks: list[str] = []
    current = ""
    for piece in _pieces(script, target):
        if current and len(current) + len(piece) + 2 > target:
            chunks.append(current)
            current = piece
        else:
            current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks
