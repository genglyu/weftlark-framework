"""Bind a frozen wrist experiment to the optional practice exchange reader."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = (104729, 130363, 155921, 181081, 206369)
TRAIN = (8,) * 6 + (1, 1, 2, 4, 8, 16)
FILES = ("public/BRIEF.md", "author/policy.py", "sim/sim.py", "eval/design.py",
         "eval/workers.py", "eval/run.py")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def ident(obj):
    return sha(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii"))


def subject(machine):
    return f"w{machine}"


def sample(machine, tool, data, seed, n, changed):
    return dict(context=ident([machine, tool]), batch=ident([data, seed, n, changed]))


def schedule(root, seed):
    # Rebuild the schedule without consulting measured steps or results.
    sources = {s: sha((root / s).read_bytes()) for s in FILES}
    recipe = ident([sha((HERE / "PLAN.md").read_bytes()), sources, seed])
    rounds = []
    for g, n in enumerate(TRAIN, 1):
        inputs = {}
        for m in range(4):
            tool = m + 4 * (g > 6)
            key = f"{seed}-train-{g}-{tool}"
            draw = int(sha(f"{seed}-step-{g}-{m}".encode("ascii"))[:8], 16)
            inputs[subject(m)] = sample(m, tool, key, draw, n, g == 7)
        groups = {}
        for arm in ("IS" if g <= 6 else "ISF"):
            links = {s: [k for k in inputs if k != s and arm == "S" and g > 1] for s in inputs}
            prev = "S" if arm == "F" and g == 7 else arm
            groups[arm] = {"from": prev if g > 1 else None, "links": links}
        rounds.append(dict(inputs=inputs, groups=groups))
    return dict(recipe=recipe, cpu_ns="500000000", candidates=8, bytes=16384, rounds=rounds)


def project(plan, rows):
    refs = {r["id"]: ident(r) for r in rows}
    if len(refs) != len(rows):
        raise ValueError("repeated step")
    steps = [{} for _ in plan["rounds"]]
    pin = ident(plan)
    for r in rows:
        n, group, m = r["generation"], r["arm"], r["machine"]
        s = subject(m)
        if not 1 <= n <= len(steps) or s in steps[n - 1].get(group, {}):
            raise ValueError("invalid slot")
        prev = r["prev"]
        parent = dict(run=refs[prev], state=r["prev_state"]) if prev is not None else None
        inbox = {}
        for entry in r["mail"]:
            sender = subject(int(entry["from"].split("-")[-1]))
            inbox[sender] = dict(run=refs[entry["from"]], packet=entry["sha256"])
        if len(inbox) != len(r["mail"]) or list(inbox) != sorted(inbox):
            raise ValueError("repeated or unordered sender")
        measured = sample(m, r["tool"], r["input"], r["step_seed"], r["n"], r["swapped"])
        slot = ident(dict(plan=pin, round=n, group=group, subject=s))
        steps[n - 1].setdefault(group, {})[s] = dict(
            on=slot, input=measured, run=refs[r["id"]], state=r["state"],
            parent=parent, mail=inbox, packet=r["packet"]["sha256"], bytes=r["packet"]["bytes"],
            candidates=len(r["log"]["candidates"]), cpu_ns=str(r["cpu_ns"]))
    return dict(plan=plan, steps=steps)


def check(root, reader, seeds):
    # First run eval/report.py to verify raw inputs, artifacts and scoring.
    pins = json.loads((HERE / "plans.json").read_text())
    rows = [json.loads(line) for line in (root / "steps.jsonl").read_text().splitlines()]
    if {r["seed"] for r in rows} != set(seeds):
        raise ValueError("wrong seed coverage")
    for seed in seeds:
        plan = schedule(root / "sources", seed)
        packet = project(plan, [r for r in rows if r["seed"] == seed])
        reply = subprocess.run([reader, "--exchange", pins[str(seed)]], check=True,
                               input=json.dumps(packet) + "\n", text=True, capture_output=True)
        result = json.loads(reply.stdout)
        if result["error"] is not None:
            raise ValueError((seed, result))
        print(seed, json.dumps(result["totals"], sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pins", type=Path, help="prepare pins from frozen source directory")
    parser.add_argument("--multi", action="store_true", help="supplemental four-pad experiment")
    parser.add_argument("result", type=Path, nargs="?")
    parser.add_argument("reader", nargs="?")
    args = parser.parse_args()
    seeds = tuple(s + 1000000 for s in SEEDS) if args.multi else SEEDS
    if args.pins:
        print(json.dumps({s: ident(schedule(args.pins, s)) for s in seeds}, indent=2))
    elif args.result and args.reader:
        check(args.result, args.reader, seeds)
    else:
        parser.error("supply --pins SOURCE or RESULT READER")
