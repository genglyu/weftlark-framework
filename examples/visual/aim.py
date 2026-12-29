"""Propose one step from an overhead RGB view of a color-marked planar elbow."""

import hashlib
import io
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def center(mask):
    y, x = np.where(mask)
    if not 40 <= len(x) <= 500 or max(np.ptp(x), np.ptp(y)) > 35:
        raise ValueError("ambiguous marker")
    return complex(x.mean(), -y.mean())


def markers(png):
    with Image.open(io.BytesIO(png)) as im:
        r, g, b = np.asarray(im).transpose(2, 0, 1)
    return (
        center((r > 210) & (g > 100) & (b < 60)),
        center((r < 90) & (g > 190) & (b < 110)),
        center((r > 190) & (g < 80) & (b > 50)),
        center((r < 80) & (g > 185) & (b > 190)),
    )


def angle(z):
    return math.atan2(z.imag, z.real)


def rotate(z, mrad):
    return z * complex(math.cos(mrad / 1000), math.sin(mrad / 1000))


def propose(view, png):
    request = dict(frame=view["frame"], delta_mrad=None, finish=False)
    if hashlib.sha256(png).hexdigest() != view["rgb"]:
        return request, None
    try:
        base, elbow, tip, target = markers(png)
        u, v, goal = elbow - base, tip - elbow, target - base
        a, b = abs(u), abs(v)
        if not 0 < angle(v / u) < math.pi:
            raise ValueError("wrong elbow branch")
        bend = math.acos((abs(goal) ** 2 - a * a - b * b) / (2 * a * b))
        reach = angle(goal) - math.atan2(b * math.sin(bend), a + b * math.cos(bend))
        ok = abs(target - tip) <= 2.0
        steps = []
        for gap in (reach - angle(u), bend - angle(v / u)):
            n = round(math.remainder(gap, math.tau) * 1000)
            limit = view["max_delta_mrad"]
            steps.append(0 if ok else max(-limit, min(limit, n)))
        for old, delta, (lo, hi) in zip(
            view["commanded_mrad"], steps, view["limits_mrad"], strict=True
        ):
            if not lo <= old + delta <= hi:
                raise ValueError("limit")
        next_tip = base + rotate(u, steps[0]) + rotate(v, sum(steps))
        return dict(frame=view["frame"], delta_mrad=steps, finish=ok), dict(
            error_px=round(abs(target - tip), 2),
            next_tip_px=[round(next_tip.real, 2), round(-next_tip.imag, 2)],
        )
    except (ValueError, OSError, ZeroDivisionError):
        return request, None


if __name__ == "__main__":
    path = Path(sys.argv[1])
    reply, prediction = propose(
        json.loads(path.read_text()), path.with_suffix(".png").read_bytes()
    )
    print(json.dumps(prediction), file=sys.stderr)
    print(json.dumps(reply))
