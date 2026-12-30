"""Fixed application, paired scene order and independent expected outcomes."""

from pathlib import Path
from random import Random

from examples.catch import bench, plan
from weftlark.lock import digest, parse, require

BASE = Path(__file__).resolve().parents[2]
DOC = BASE / "docs/validation/peripherals"
PROGRAM = BASE / "docs/validation/catch/program.json"
RELEASE = "6d5524f4556c78cb2725c500766189fe6f7c4263b6782de3321518a000239876"
NEW = tuple(
    bench.Scene(h, x, f)
    for h in (242, 246, 250, 254, 258)
    for x in (-1, 1)
    for f in ("normal", "pulse")
)
SCENES = plan.HOLDOUT + NEW
SEEDS = (20261230, 90017)
ROUTES = ("original", "direct", "converted", "both", "fallback")


def unchanged():
    files = parse((DOC / "application.json").read_bytes())
    require(
        set(files)
        == {str(p.relative_to(BASE)) for p in (BASE / "examples/catch").glob("*.py")}
        | {str(PROGRAM.relative_to(BASE))},
        "application_inventory",
    )
    for path, expected in files.items():
        require(digest((BASE / path).read_bytes()) == expected, "application_changed")
    return files


def modules(route, seed):
    from .hardware import ARRAY, DEPTH, SWITCH, UNKNOWN, Module

    rng = Random(seed)
    a, b, d, u = rng.sample(range(100, 9999), 4)
    layout = [Module(DEPTH, d)]
    if route in ("direct", "both", "fallback"):
        layout.append(Module(SWITCH, a, reverse=route == "fallback"))
    if route in ("converted", "both", "fallback"):
        layout.append(Module(ARRAY, b))
    if route in ("both", "fallback"):
        layout.append(Module(UNKNOWN, u))
    if route not in ROUTES[1:]:
        raise ValueError("no_such_fixture")
    rng.shuffle(layout)
    return layout
