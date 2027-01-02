"""Replay one fresh feedback export and inspect facts absent from base messages."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "protocol/examples/decisions/feedback-cases.json"


def lines(data):
    return [json.loads(line) for line in data.splitlines()]


def canonical(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False)


def check_position(domain, events, cause, pos):
    """Independently derive the target grade from the expected plant and sources."""
    name = domain["case"]
    control = {"sensor": "encoder", "calibration": "encoder.zero", "other_roots": []}
    assert domain["control"] == control, name
    reading = domain["position"]
    verifications = [e for e in events if e["op"] == "verify"]
    effects = [e for e in events if e["op"] == "effect"]
    assert len(effects) == int(name != "missing")
    assessed = cause == "finished" and name != "missing"
    assert len(verifications) == int(assessed) and (reading is not None) == assessed, name
    if not assessed:
        assert domain["gap"] is None
        return
    effect, = effects
    verify, = verifications
    grant, = [e for e in events if e["op"] == "delegate"]
    for key in ("resource", "task", "generation", "proof", "sampled_ns", "clock", "context", "error_ns"):
        assert canonical(reading[key]) == canonical(effect[key]), (name, key)
    for key in ("goal", "criterion"):
        assert reading[key] == grant[key] == verify[key], (name, key)
    assert reading["capture"] == "inspection.1" and reading["subject"] == "carriage"
    assert reading["unit"] == "mm" and reading["quantity"] == "position"
    assert type(reading["value"]) is int
    assert reading["value"] == pos + (5 if name in ("same", "calibration") else 0)
    sources = reading["sources"]
    assert sources == {
        "sensor": "encoder" if name == "same" else "scale",
        "calibration": "encoder.zero" if name in ("same", "calibration") else "bench.zero",
        "other_roots": None if name == "untraced" else [],
    }
    roots = {control["sensor"], control["calibration"], *control["other_roots"]}
    known = sources["other_roots"] is not None
    shared = roots.intersection({sources["sensor"], sources["calibration"], *(sources["other_roots"] or [])})
    target = "unknown"
    if known and not shared:
        target = "pass" if abs(reading["value"] - 47) <= 1 else "fail"
    assert verify["target"] == target and verify["proof"] == reading["proof"], name
    assert bool(domain["gap"]) == (target == "unknown")


def check_corrupt_records(domain, events, cause, pos):
    reading = domain["position"]
    for bad in (
        domain | {"position": None},
        domain | {"position": reading | {"unit": "cm"}},
        domain | {"position": reading | {"goal": "other"}},
        domain | {"control": reading["sources"]},
    ):
        try:
            check_position(bad, events, cause, pos)
        except AssertionError:
            continue
        raise AssertionError(f"accepted corrupted position record {bad}")


def check(folder, reader):
    assert (folder / "complete").is_file()
    total = 0
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]
    for name, mm, writes, acks, asks, phase, cause, outcome in rows:
        raw = (folder / f"{name}.events.jsonl").read_bytes()
        events = lines(raw)
        recorded = lines((folder / f"{name}.replies.jsonl").read_bytes())
        actual = lines(subprocess.run(
            reader, input=raw, stdout=subprocess.PIPE, timeout=30, check=True).stdout)
        domain = json.loads((folder / f"{name}.domain.json").read_bytes())
        assert domain["case"] == name and domain["world"] == "simulation"
        assert len(recorded) == len(events) == len(actual) == domain["events"] and not domain["dropped"]
        for i, (a, b) in enumerate(zip(actual, recorded), start=1):
            assert canonical(a) == canonical(b), (name, i, a, b)
        total += len(events)
        last = actual[-1]
        assert (last["phase"], last["cause"], last["outcome"]) == (phase, cause, outcome), name
        assert sum(e["op"] == "ask" for e in events) == asks
        assert sum(e["op"] == "ack" for e in events) == acks
        commits = [r["write"] for r in actual if r["write"] is not None]
        assert len(domain["motion"]) == len(commits) == writes
        pos = 0
        for i, (w, move) in enumerate(zip(commits, domain["motion"]), start=1):
            dx, = w["values"]
            if name == "slip" and i == 2:
                dx //= 2
            if name not in ("jam", "jam_held"):
                pos += dx
            assert move == {"seq": w["seq"], "end_ns": w["ends_ns"], "mm": pos}, (name, i)
        assert pos == mm
        assert [r["code"] for r in actual if not r["ok"]] == (["stale_sample"] if name == "stale" else [])
        if name == "stale":
            assert commits[0]["seq"] == 2
        if name == "recover":
            advice, = [e for e in events if e["op"] == "advise"]
            resume, = [e for e in events if e["op"] == "resume"]
            obs, = [e for e in events if e["op"] == "observe" and e["sample"] == resume["sample"]]
            assert int(obs["sampled_ns"]) - int(obs["error_ns"]) > int(advice["at_ns"])
        check_position(domain, events, cause, pos)
        if name == "normal":
            check_corrupt_records(domain, events, cause, pos)
    print(f"Feedback audit matched {len(rows)} scenarios and {total} events")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) < 3:
        raise SystemExit("use python3 -B tools/checks/feedback.py EXPORTER READER [ARGS...]")
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "feedback"
        subprocess.run([sys.argv[1], output], check=True, timeout=30)
        check(output, sys.argv[2:])
