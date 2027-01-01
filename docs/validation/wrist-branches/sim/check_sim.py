"""Run from the experiment directory with python3 -B sim/check_sim.py."""
from pathlib import Path
from time import perf_counter

import numpy as np

if __package__:
    from .sim import DEMO_SEEDS, TOOLS, make
else:
    from sim import DEMO_SEEDS, TOOLS, make


def check_demo():
    path = Path(__file__).resolve().parent.parent / "public" / "demo.npz"
    with np.load(path, allow_pickle=False) as demo:
        assert set(demo.files) == {"rgb", "opening", "label"}
        for name, shape in zip(("rgb", "opening", "label"), ((96, 64, 64, 3), (96,), (96, 2))):
            assert demo[name].shape == shape
        for index, (tool, seed) in enumerate(DEMO_SEEDS):
            expected = make(tool, seed, 48)
            for name, data in zip(("rgb", "opening", "label"), expected[:3]):
                actual = demo[name][index * 48 : (index + 1) * 48]
                assert actual.dtype == data.dtype and np.array_equal(actual, data)


def check_repeatability():
    # Include both sides of a render batch boundary.
    for n in (0, 1, 257):
        reference = make(-1, 98641, n)
        for tool in TOOLS:
            a = make(tool, 98641, n)
            b = make(tool, 98641, n)
            for i in range(3):
                assert np.array_equal(a[i], b[i])
            for key in a[3]:
                assert np.array_equal(a[3][key], b[3][key])
            assert np.array_equal(reference[1], a[1])
            for key in ("kind", "radius"):
                assert np.array_equal(reference[3][key], a[3][key])


def check_frames(tool, seed, n):
    start = perf_counter()
    rgb, opening, label, m = make(tool, seed, n)
    elapsed = perf_counter() - start
    assert rgb.dtype == np.uint8 and rgb.shape == (n, 64, 64, 3)
    assert opening.dtype == np.float32 and opening.shape == (n,)
    assert label.dtype == np.int16 and label.shape == (n, 2)
    assert ((opening >= 0) & (opening <= 1)).all()
    own, target = m["self"], m["target"]
    assert own.shape == target.shape == (n, 64, 64)
    assert own.dtype == target.dtype == bool
    assert not (own & target).any()
    # With this camera fixed to the wrist, a given projected stroke fixes
    # the entire occluding silhouette, independently of table and object.
    stroke = np.rint(opening * TOOLS[tool].travel).astype(int)
    silhouettes = set()
    for s in range(TOOLS[tool].travel + 1):
        masks = own[stroke == s]
        assert len(masks) and (masks == masks[0]).all()
        silhouettes.add(np.packbits(masks[0]).tobytes())
    assert len(silhouettes) == TOOLS[tool].travel + 1

    visible, absent, hidden = (m["kind"] == i for i in range(3))
    assert (visible | absent | hidden).all()
    centre, radius = m["centre"], m["radius"]
    assert np.isin(radius, (4, 5, 6)).all()
    assert (np.minimum(centre, 63 - centre)[~absent] > radius[~absent, None]).all()
    assert (centre[absent] == -1).all() and (label[~visible] == -1).all()
    assert np.array_equal(centre[visible], label[visible])
    assert (m["attempts"][visible] >= 1).all() and (m["attempts"][~visible] == 0).all()
    assert target[visible, label[visible, 1], label[visible, 0]].all()

    # Independently enumerate pixel centres via a local stencil. In particular
    # reconstruct hidden disks from geometry rather than a visibility flag.
    count = target.sum((1, 2))
    assert not count[~visible].any()
    fractions = []
    for r in (4, 5, 6):
        ids = np.flatnonzero((radius == r) & ~absent)
        offsets = [(x, y) for x in range(-r, r + 1) for y in range(-r, r + 1)
                   if x*x + y*y <= r*r]
        x, y = (centre[ids, None, :] + offsets).transpose(2, 0, 1)
        pixels = (ids[:, None], y, x)
        assert np.array_equal(target[pixels], ~own[pixels])
        assert np.array_equal(target[pixels].sum(1), count[ids])
        assert own[pixels][hidden[ids]].all()
        fractions.extend(count[ids[visible[ids]]] / len(offsets))
    fractions = np.array(fractions)
    assert len(fractions) == visible.sum() and fractions.min() >= 0.6
    colour = rgb[target].astype(np.int16)
    assert (colour[:, 0] - colour[:, 2] > 100).all()
    totals = np.array([visible.sum(), absent.sum(), hidden.sum(),
                       (fractions < 1).sum(), (m["attempts"] > 1).sum(),
                       m["attempts"].sum() - visible.sum()], dtype=int)
    print(f"{tool:>3} " + " ".join(f"{v:>6}" for v in totals)
          + f" {fractions.min():>7.2%} {own.mean():>7.2%} {elapsed*1000/n:>7.3f}")
    return totals, elapsed


def main():
    check_demo()
    check_repeatability()
    n = 2048
    print(f"NumPy {np.__version__}, {n} frames/tool, seed = 898100 + tool")
    print(" id    vis absent hidden   part redraw reject min_vis    self   ms/fr")
    rows = [check_frames(tool, 898100 + tool, n) for tool in sorted(TOOLS)]
    totals, times = zip(*rows)
    elapsed = sum(times)
    print("all " + " ".join(f"{v:>6}" for v in np.sum(totals, axis=0)))
    print(f"Generation {elapsed:.3f} s for {n*len(rows)} frames, "
          f"{elapsed*1000/(n*len(rows)):.3f} ms/frame")


if __name__ == "__main__":
    main()
