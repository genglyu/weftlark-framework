"""Isolate post-interrupt numerical drift using a fresh stage and zero applied force."""

import argparse
import itertools
from pathlib import Path

from weftlark.lock import require
from weftlark.sim.archive import save_json, table
from weftlark.sim.transport import PhysX

from .transition_model import DV, DX


def probe(out):
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    with PhysX(out / "kit.log") as worker:
        save_json(
            out / "setup.json",
            dict(
                image=worker.image_id,
                version=worker.version,
                force_mn=0,
                duration_ms=10,
                limits=[DX, DV],
            ),
        )
        for dt, distance, sign, speed in itertools.product(
            (1, 2),
            (0, 8, 16, 24, 28, 30, 31, 31.25, 32, 34, 40, 48),
            (-1, 1),
            (65.18, 75, 95, 96.05),
        ):
            x0, v0 = worker.reset_cart(dt, (sign * distance, sign * speed))
            states = worker.cart_tick(0)
            require(len(states) == 10 // dt, "missing physics step")
            dx = max(abs(x - x0 - v0 * (i + 1) * dt / 1000) for i, (x, _) in enumerate(states))
            dv = max(abs(v - v0) for _, v in states)
            rows.append(
                dict(
                    step_ms=dt,
                    x0_mm=x0,
                    v0_mm_s=v0,
                    max_dx_mm=dx,
                    max_dv_mm_s=dv,
                    within=(dx <= DX and dv <= DV),
                )
            )
    (out / "drift.csv").write_text(table(rows))
    print(f"{len(rows)} unpowered runs | {sum(not r['within'] for r in rows)} outside model")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    probe(p.parse_args().out)
