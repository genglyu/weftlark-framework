"""Orthographic wrist camera over a flat work surface. No dynamics or real data."""
from pathlib import Path
from typing import NamedTuple

import numpy as np

X = np.arange(64, dtype=np.int16)[None, None, :]
Y = X.transpose(0, 2, 1)


class Tool(NamedTuple):
    edge: str             # edge from which the fingers enter the image
    offset: int           # optical centre offset across the closing direction
    row: int              # pad centre along the direction of the stem
    stagger: int          # two tips displaced in opposite directions
    travel: int           # one finger's stroke, in projected pixels
    radius: int           # radius of the round pad
    half: int             # stem half width
    bend: int             # outward dogleg of the stem
    split: bool = False   # two pads per finger


TOOLS = {
    -1: Tool("bottom", -2, 34, 0, 14, 6, 4, 3),
    -2: Tool("top", 2, 27, 3, 12, 7, 3, 0),
    0: Tool("bottom", 0, 30, 0, 15, 6, 3, 0),
    1: Tool("top", 1, 32, 2, 13, 7, 3, 5),
    2: Tool("bottom", -2, 22, 5, 12, 7, 4, 6),
    3: Tool("top", 0, 27, 0, 14, 6, 3, 4, True),
    4: Tool("bottom", 1, 35, 0, 13, 7, 4, 0),
    5: Tool("top", -2, 29, 1, 15, 6, 4, 4),
    6: Tool("left", 0, 25, -4, 15, 6, 3, 4),
    7: Tool("radial", 0, 32, 0, 12, 6, 3, 0),
}

DEMO_SEEDS = ((-1, 63041), (-2, 63042))


def _gripper(t, opening):
    """Draw the foreground. Movable pads and jaws are rigid in each finger."""
    arm = np.zeros((len(opening), 64, 64), bool)
    distance = np.full(arm.shape, 32767, np.int16)
    tips = []
    stroke = np.rint(opening[:, None, None] * t.travel).astype(np.int16)

    def pad(x, y):
        tips.append(np.column_stack((x.ravel(), y.ravel())))
        np.minimum(distance, (X - x)**2 + (Y - y)**2, out=distance)

    if t.edge == "radial":
        # Three fingers on radial slides 120 degrees apart.
        for dx, dy in ((0, -1000), (866, 500), (-866, 500)):
            x = 32 + np.rint((stroke + 10) * (dx / 1000)).astype(np.int16)
            y = 32 + np.rint((stroke + 10) * (dy / 1000)).astype(np.int16)
            pad(x, y)
            u, v = (X - x).astype(np.int32), (Y - y).astype(np.int32)
            arm |= (u * dx + v * dy >= 0) & (np.abs(u * dy - v * dx) <= 1000 * t.half)
    else:
        # Local v increases towards the wrist support, local u along the slide.
        u, v = {"bottom": (X, Y), "top": (X, 63 - Y), "left": (Y, 63 - X)}[t.edge]
        for side in (-1, 1):
            cx = 32 + t.offset + side * (t.radius + 1 + stroke)
            cy = np.full_like(cx, t.row + side * t.stagger)
            along = v - cy
            centre = cx + side * np.clip((along - 1) // 2, 0, t.bend)
            arm |= (along >= (-7 if t.split else 0)) & (np.abs(u - centre) <= t.half)
            for delta in ((-7, 7) if t.split else (0,)):
                tip = cy + delta
                if t.edge == "left":
                    pad(63 - tip, cx)
                else:
                    pad(cx, tip if t.edge == "bottom" else 63 - tip)
    pads = distance <= t.radius**2
    return arm | pads, pads, distance, np.stack(tips, axis=1)


def _place(rng, kind, radius, tool, tips):
    # 0 = visible, 1 = absent, 2 = completely behind a pad.
    n = len(tool)
    centre = np.full((n, 2), -1, np.int16)
    hidden = np.flatnonzero(kind == 2)
    if len(hidden):
        centre[hidden] = tips[hidden, rng.integers(tips.shape[1], size=len(hidden))]
    pending = np.flatnonzero(kind == 0)
    attempts = np.zeros(n, np.int32)
    dy, dx = np.mgrid[-6:7, -6:7].astype(np.int16)
    dx, dy = dx.ravel(), dy.ravel()
    while len(pending):
        attempts[pending] += 1
        r = radius[pending, None]
        xy = rng.integers(r + 1, 63 - r, size=(len(pending), 2), dtype=np.int16)
        x, y = xy[:, 0], xy[:, 1]
        disc = dx**2 + dy**2 <= r**2
        blocked = tool[pending[:, None], (y[:, None] + dy).clip(0, 63),
                       (x[:, None] + dx).clip(0, 63)]
        ok = ~tool[pending, y, x] & (5 * (disc & blocked).sum(1) <= 2 * disc.sum(1))
        centre[pending[ok]] = xy[ok]
        pending = pending[~ok]
    return centre, attempts


def _batch(t, rng, positions, n):
    def draw(low, high):
        return rng.integers(low, high, size=(n, 1, 1), dtype=np.int16)

    opening = rng.random(n, dtype=np.float32)
    kind = np.searchsorted([76, 92], draw(0, 100).ravel(), side="right").astype(np.uint8)
    r = draw(4, 7)
    own, pads, pad_d2, tips = _gripper(t, opening)
    xy, attempts = _place(positions, kind, r.ravel(), own, tips)
    d2 = (X - xy[:, 0, None, None])**2 + (Y - xy[:, 1, None, None])**2
    target = (d2 <= r**2) & (kind[:, None, None] == 0) & ~own
    label = xy.copy()
    label[kind != 0] = -1

    # Warm painted jig markings under the workpiece. Pads and workpieces
    # share both paint distribution and bevel profile.
    u, v = np.abs(X - draw(0, 64)), np.abs(Y - draw(0, 64))
    long, short = draw(7, 21), draw(1, 4)
    mark = np.where(draw(0, 2) == 0, (u <= long) & (v <= short),
                    (v <= long) & (u <= short)) & (draw(0, 4) != 0)
    material = mark.astype(np.uint8)
    material[target], material[own], material[pads] = 2, 3, 4

    def paint():
        return np.column_stack([draw(179, 232).ravel(), draw(46, 111).ravel(),
                                draw(18, 49).ravel()])

    table = draw(87, 164).reshape(n, 1) + np.array([0, 5, 9], np.int16)
    steel = draw(47, 104).reshape(n, 1) + np.array([-9, 3, 17], np.int16)
    palette = np.stack((table, paint(), paint(), steel, paint()), axis=1)
    rgb = palette[np.arange(n)[:, None, None], material]
    light = ((X - 32) * draw(-10, 11) + (Y - 32) * draw(-10, 11)) // 32
    light += draw(-7, 8)
    seam = ((X + draw(0, 32)) % 32 == 0) | ((Y + draw(0, 32)) % 32 == 0)
    light -= 8 * (seam & (material == 0))
    light[:, 2:, 2:] -= 23 * (own[:, :-2, :-2] & ~own[:, 2:, 2:])
    light -= 20 * ((target & (d2 > (r - 1)**2)) | (pads & (pad_d2 > (t.radius - 1)**2)))
    rgb += light[..., None]
    rgb += rng.integers(-3, 4, size=rgb.shape, dtype=np.int8)
    meta = {"self": own, "target": target, "kind": kind, "radius": r.ravel(),
            "centre": xy, "attempts": attempts}
    return rgb.clip(0, 255).astype(np.uint8), opening, label, meta


def make(tool: int, seed: int, n: int):
    """Return (uint8 RGB, float32 opening, int16 xy, simulator-only metadata)."""
    if tool not in TOOLS or n < 0:
        raise ValueError("unknown tool or negative frame count")
    scene, positions = map(np.random.default_rng, np.random.SeedSequence(seed).spawn(2))
    rgb = np.empty((n, 64, 64, 3), np.uint8)
    opening = np.empty(n, np.float32)
    label = np.empty((n, 2), np.int16)
    meta = {}
    for start in range(0, max(1, n), 256):
        s = slice(start, min(n, start + 256))
        rgb[s], opening[s], label[s], m = _batch(TOOLS[tool], scene, positions, s.stop - start)
        for key, value in m.items():
            if key not in meta:
                meta[key] = np.empty((n, *value.shape[1:]), value.dtype)
            meta[key][s] = value
    return rgb, opening, label, meta


if __name__ == "__main__":
    demo = [make(tool, seed, 48)[:3] for tool, seed in DEMO_SEEDS]
    rgb, opening, label = map(np.concatenate, zip(*demo))
    np.savez_compressed(Path(__file__).resolve().parent.parent / "public" / "demo.npz",
                        rgb=rgb, opening=opening, label=label)
