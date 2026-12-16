"""Estimate scene translation by agreement among independent textured patches."""
from io import BytesIO
from statistics import median
from PIL import Image, ImageChops, ImageStat


def decode(data):
    with Image.open(BytesIO(data), formats=["JPEG"]) as img:
        return img.convert("L").resize((160, 90), Image.Resampling.BOX)


def offset(before, after):
    votes = []
    for y in (16, 37, 58):
        for x in (20, 54, 88, 122):
            tile = before.crop((x, y, x+18, y+16))
            if ImageStat.Stat(tile).stddev[0] < 12:
                continue
            scores = []
            for dy in range(-14, 15):
                for dx in range(-16, 17):
                    other = after.crop((x+dx, y+dy, x+dx+18, y+dy+16))
                    hist = ImageChops.difference(tile, other).histogram()
                    scores.append((sum(i*n for i,n in enumerate(hist))/288, dx, dy))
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
