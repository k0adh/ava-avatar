"""Estimate scene translation by agreement among independent textured patches."""
from io import BytesIO
from statistics import median
from PIL import Image, ImageChops, ImageStat


FRAME = (160, 90)
PATCH = (18, 16)


def decode(data):
    with Image.open(BytesIO(data), formats=["JPEG"]) as img:
        return img.convert("L").resize(FRAME, Image.Resampling.BOX)


def _search(x, y):
    # Each probe moves one axis. Allow half a frame of travel along either
    # axis, retaining the original tolerance for drift across it. Only
    # compare real pixels where the entire patch remains in the frame.
    width, height = FRAME
    for dy in range(max(-y, -height // 2), min(height - PATCH[1] - y, height // 2) + 1):
        reach = width // 2 if abs(dy) <= 14 else 16
        for dx in range(max(-x, -reach), min(width - PATCH[0] - x, reach) + 1):
            yield dx, dy


def offset(before, after):
    votes = []
    w, h = PATCH
    for y in (7, 27, 47, 67):
        for x in (20, 54, 88, 122):
            tile = before.crop((x, y, x+w, y+h))
            if ImageStat.Stat(tile).stddev[0] < 12:
                continue
            scores = []
            for dx, dy in _search(x, y):
                other = after.crop((x+dx, y+dy, x+dx+w, y+dy+h))
                err = sum(ImageChops.difference(tile, other).tobytes()) / (w*h)
                scores.append((err, dx, dy))
            err, dx, dy = min(scores)
            rival = min(e for e,a,b in scores if max(abs(a-dx), abs(b-dy)) > 2)
            if err < 22 and rival > err*1.2 + 2:
                votes.append((dx,dy))
    unknown = {"scene": "inconclusive", "usable_tiles": len(votes)}
    if len(votes) < 4:
        return unknown
    dx, dy = map(median, zip(*votes))
    count = sum(max(abs(a-dx),abs(b-dy)) <= 2 for a,b in votes)
    if count < max(4, len(votes)*0.7):
        return unknown
    return {"scene": "shifted" if max(abs(dx),abs(dy)) >= 2 else "no_clear_shift",
            "dx_160": dx, "dy_90": dy, "agreeing_tiles": count,
            "usable_tiles": len(votes)}
