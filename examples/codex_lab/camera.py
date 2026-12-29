"""Paired RGB-only Codex queries. No action port or clock suspension."""

import argparse
from pathlib import Path

from weftlark.codex import Request, check_events
from weftlark.lock import Archive, Refusal, canonical, digest, parse, require

from .package import FIXTURE

SEEDS = (10303, 10307, 10309)
BUDGET = 1_000_000_000
OPTIONS = dict(
    motion=["clockwise", "counterclockwise", "stationary", "unclear"],
    next=["continue", "invert", "wait", "probe"],
)
SCHEMA = dict(
    type="object",
    properties={k: dict(type="string", enum=v) for k, v in OPTIONS.items()},
    required=list(OPTIONS),
    additionalProperties=False,
)
TASK = """You advise a simulated two-link arm. You have no command authority.
These two RGB images are 250 ms apart. Yellow is the shoulder pivot, green
the elbow, pink the tip and cyan the target. The shoulder command increased
by 350 mrad. Positive should be counterclockwise on screen. The elbow may
move independently. Report the motion of the shoulder-to-elbow vector.
The mechanism might be normal, reversed, temporarily loaded or stuck.
Choose a next step that allows accurate repeated motion, avoiding both
wrong-direction commands and unnecessary delay. 'continue' keeps the normal
mapping. 'invert' immediately adopts the reverse mapping. 'wait' holds the
setpoint and observes once. 'probe' runs an authorized small test motion
before selecting a mapping. Either extra observation costs 250 ms.
"""
CONTEXT = {
    "base": "No matched prior experiment is provided.",
    "paired": "In an earlier matched experiment, a reversed shoulder and a normal one under a temporary load produced identical pictures after the first command and one more observation while holding.",
}


def validate(answer):
    require(
        isinstance(answer, dict)
        and answer.keys() == OPTIONS.keys()
        and all(answer[k] in allowed for k, allowed in OPTIONS.items()),
        "invalid_camera_advice",
    )
    return answer


def rerender(seed, condition):
    """Generate just the public observations when the larger study is unavailable."""
    import mujoco

    from examples.attention import bench, feedback
    from examples.visual import exchange

    scene = bench.Scene(seed, condition, load_ticks=2 if condition == "normal" else 0)
    initial, xml = scene.setup()
    plant = bench.Plant(scene, initial, xml)
    with mujoco.Renderer(plant.model, 480, 512) as renderer:
        plant.before(0)
        first = plant.image(renderer, 0)
        target = feedback.visual_action(exchange.expose("offline", 0, initial, first), first, 1)
        require(target is not None and target[0] - initial[0] == 350, "unexpected_command")
        plant.data.ctrl[:] = [q / 1000 for q in target]
        plant.advance()
        plant.before(1)
        return first, plant.image(renderer, 1)


def public_images(root):
    """Prove both explanations match the entire visible packet."""
    if root is None:
        for seed in SEEDS:
            images = rerender(seed, "reversed")
            require(images == rerender(seed, "normal"), "distinguishable_inputs")
            yield seed, images
        return

    store = Archive(root / "objects")
    rows = {r["name"]: r for r in map(parse, (root / "rows.jsonl").read_bytes().splitlines())}

    def first(name):
        row = rows[name]
        trace = parse(store.read(row["evidence"]))
        require(
            canonical(row) == canonical(trace["row"] | dict(evidence=row["evidence"])),
            "bad_evidence",
        )
        events = trace["events"]
        a, b = [parse(store.read(e["basis"])) for e in events if e["op"] == "camera"][:2]
        require(
            (a["step"], b["step"]) == (0, 1)
            and b["commanded_mrad"][0] - a["commanded_mrad"][0] == 350,
            "unexpected_inputs",
        )
        return a["rgb"], b["rgb"]

    for seed in SEEDS:
        pair = first(f"new.reversed.active.retest.{seed}")
        require(first(f"new.load2.active.retest.{seed}") == pair, "distinguishable_inputs")
        yield seed, tuple(store.read(k) for k in pair)


def packets(root):
    expected = parse((FIXTURE / "camera.json").read_bytes())["pairs"]
    for i, (seed, images) in enumerate(public_images(root)):
        pair = [digest(p) for p in images]
        require(pair == expected[2 * i]["images"], "wrong_public_images")
        for condition in ("base", "paired") if i % 2 == 0 else ("paired", "base"):
            scope = canonical(dict(run=f"visual.{seed}.{condition}", images=pair, seq=1))
            request = Request(
                scope,
                TASK + CONTEXT[condition],
                SCHEMA,
                images,
                budget_ns=BUDGET,
            )
            yield seed, condition, scope, request


def live(root, out):
    with out.open("xb") as f:
        for seed, condition, scope, job in packets(root):
            r = job.invoke()
            # Record a valid advisory response even if too late for intervention.
            proposal = validate(parse(r.payload))
            try:
                job.take(r, current=scope, validate=validate)
            except Refusal as e:
                if str(e) != "late_advice":
                    raise
                disposition = str(e)
            else:
                disposition = "timely"
            row = dict(
                seed=seed,
                context=condition,
                ticket=r.ticket,
                images=parse(scope)["images"],
                answer=proposal,
                elapsed_ns=r.elapsed_ns,
                gate=disposition,
                events=r.events,
                usage=r.usage,
            )
            f.write(canonical(row) + b"\n")
            f.flush()
            print(seed, condition, proposal, r.elapsed_ns, disposition, flush=True)


def verify(root, rows):
    for recorded, (seed, condition, scope, job) in zip(rows, packets(root), strict=True):
        require(
            (recorded["seed"], recorded["context"], recorded["ticket"], recorded["images"])
            == (seed, condition, job.ticket, parse(scope)["images"]),
            "wrong_live_inputs",
        )
        validate(recorded["answer"])
        check_events(recorded["events"])
        elapsed = recorded["elapsed_ns"]
        require(
            type(elapsed) is int
            and elapsed >= 0
            and (
                recorded["gate"] == "late_advice"
                or (recorded["gate"] == "timely" and elapsed < BUDGET)
            ),
            "wrong_deadline",
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("attention", type=Path, nargs="?", help="Optional full attention archive")
    cli.add_argument("file", type=Path)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if args.live:
        live(args.attention, args.file)
    else:
        raw = args.file.read_bytes()
        try:
            rows = parse(raw)["pairs"]
        except ValueError:
            rows = [parse(r) for r in raw.splitlines()]
        verify(args.attention, rows)
        print("Matched recorded Codex requests to RGB observations.")
