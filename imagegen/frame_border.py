"""Flow sometimes prints a picture on a light sheet with an even margin. Cut only that margin."""
import io

import numpy as np
from PIL import Image

LIMIT = .05         # a margin is thin; anything wider belongs to the drawing


def margin(image):
    """(left, top, right, bottom) of an even light margin on all four sides, or None."""
    pixels = np.asarray(image.convert('RGB'), dtype=np.int16)
    height, width = pixels.shape[:2]
    if min(height, width) < 64:
        return None
    color = np.median(np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]]), axis=0)
    if color.mean() < 170:
        return None
    # A row belongs to the margin when nearly all of it, apart from the corners, has one color.
    even = np.abs(pixels - color).max(axis=2) <= 22

    def depth(lines, limit):
        count = 0
        while count <= limit and lines[count].mean() > .97:
            count += 1
        # Behind a real margin the drawing begins at once along the whole side.
        behind = lines[min(count + 3, len(lines) - 1)].mean()
        return count if 1 <= count <= limit and behind < .35 else 0

    sides = (depth(even.T, int(width * LIMIT)), depth(even, int(height * LIMIT)),
             depth(even.T[::-1], int(width * LIMIT)), depth(even[::-1], int(height * LIMIT)))
    return sides if all(sides) else None


def trim(image):
    found = margin(image)
    if not found:
        return image
    left, top, right, bottom = (value + 2 for value in found)      # the soft edge goes too
    width, height = image.size
    box = [left, top, width - right, height - bottom]
    # Keep the proportions, so nothing is stretched.
    w, h, ratio = box[2] - box[0], box[3] - box[1], width / height
    if w / h > ratio:
        cut = int(w - h * ratio); box[0] += cut // 2; box[2] -= cut - cut // 2
    else:
        cut = int(h - w / ratio); box[1] += cut // 2; box[3] -= cut - cut // 2
    return image.crop(box).resize((width, height), Image.LANCZOS)


def without_margin(data):
    """The same bytes, unless the picture has a margin."""
    with Image.open(io.BytesIO(data)) as image:
        trimmed = trim(image)
        if trimmed is image:
            return data
        out = io.BytesIO()
        trimmed.convert('RGB').save(out, 'PNG')
        return out.getvalue()
