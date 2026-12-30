"""Read the pinned SLAM archive without running any code from it."""

from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parents[3]
MS = 1_000_000
FILES = """
inputs/protocol.json inputs/timing.json inputs/wakeup.json inputs/meter.json
tools/timing.py tools/metered.py tools/wire.py tools/wakeup.py tools/cell.py tools/statement.py
data/timing/records.jsonl data/wakeup/records.jsonl
data/metered/outcomes.jsonl data/metered/runs.json.gz
data/wire/totals.json data/wire/content.json.gz data/wire/runs.json.gz
data/wire/capability.jsonl.gz data/wire/membership.jsonl.gz data/wire/use.jsonl.gz
""".split()
INDEX = "a10b4a28a928eebf1cf0c139d1ea2a560ece6e839f306292c4e3bcd95e20f00b"
PORTALS = "33ceb01e55d54ce67f6d04576d3914c5c28caba0d9954a3088accb60def76bd0"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def verify(root, names, expected):
    manifest = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
    if digest(manifest) != expected:
        raise ValueError("unexpected archive contents")


def packed(path):
    with gzip.open(path) as stream:
        return json.load(stream)


def rows(path):
    with path.open("rb") as stream:
        yield from map(json.loads, stream)


def compare(folder, target, name):
    # One independent history per line. Stream four results in lockstep.
    rust = [(target / ("weftlark-" + name)).resolve()]
    module = (
        ["weftlark.capability"] if name == "capability" else ["examples.lifecycle_peer", name]
    )
    python = [sys.executable, "-B", "-m", *module]
    opts = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=BASE)
    with (
        gzip.open(folder / (name + ".jsonl.gz")) as stream,
        subprocess.Popen(rust, **opts) as native,
        subprocess.Popen(python, **opts) as reference,
    ):
        for row in map(json.loads, stream):
            payload = canonical(row["input"]) + b"\n"
            expected = canonical(row["rust"])
            assert expected == canonical(row["python"])
            for proc in native, reference:
                proc.stdin.write(payload)
                proc.stdin.flush()
                received = json.loads(proc.stdout.readline())
                assert canonical(received) == expected, row["key"]
            yield row["key"], row["input"], row["rust"]
        for proc in native, reference:
            proc.stdin.close()
            assert not proc.stdout.read() and proc.wait(timeout=10) == 0


def wire(root, target):
    verify(root, FILES, INDEX)
    folder = root / "data/wire"
    runs = {r["paired"]: r for r in packed(folder / "runs.json.gz")}
    refs = packed(folder / "content.json.gz")
    assert len(runs) == 128 and all(digest(v) == k for k, v in refs.items())
    plans, pins, reports, totals = {}, {}, {}, {}
    first, actual = defaultdict(Counter), Counter()
    for name in ("capability", "membership", "use"):
        checked = set()
        events = 0
        for (run, variant), data, answer in compare(folder, target, name):
            assert (run, variant) not in checked
            checked.add((run, variant))
            record = runs[run]
            if name == "capability":
                events += 1
                expected = answer["error"] or "ok"
                if variant == "nominal":
                    plans[run] = digest(answer["plan"])
                    assert plans[run] == answer["plan_id"]
            elif name == "membership":
                events += len(data["events"])
                expected = {k: answer[k] for k in ("active", "held", "retiring")}
                expected["rejected"] = [
                    x["code"] for x in answer["results"] if x["code"] != "ok"
                ]
                if variant == "nominal":
                    selected = [e["selection"] for e in data["events"] if e["op"] == "bind"]
                    assert selected[0]["job"] == "read" and selected[0]["plan"] == plans[run]
                    pins[run] = digest(selected[0])
            else:
                events += 1 + len(data["watch"])
                intent = data["intent"]
                assert intent["plan"] == plans[run] and intent["membership"] == pins[run]
                expected = [
                    answer["first"]["reason"],
                    answer["actual"]["reason"],
                    [x["reason"] for x in answer["watch"]],
                ]
                first[variant][expected[0]] += 1
                actual[expected[1]] += 1
                if data["actual"] is not None:
                    proof = refs[data["actual"]["proof"]]
                    assert variant.startswith("latch.") and expected[1] == "confirmed"
                    assert proof[0] == "synthetic.answer.latch" and proof[-1] == "no.actuator"
                else:
                    assert expected[1] == "unobserved"
                if variant == "nominal":
                    fact = data["first"]["facts"]["visual"]
                    assert int(fact["arrived_ns"]) - int(intent["accepted_ns"]) == 125 * MS
                    report = refs[fact["evidence"]]
                    assert report["case"] == record["case"]
                    reports[record["case"]] = report
            assert expected == record[name][variant]
        assert len(checked) == sum(len(r[name]) for r in runs.values())
        totals[name] = dict(records=len(checked), events=events)
    assert totals == json.loads((folder / "totals.json").read_bytes()) and len(reports) == 128
    assert actual == {"confirmed": 504, "unobserved": 1672}
    return reports, dict(profiles=totals, use_first=first, use_actual=actual)


def sources(root, reports):
    # Reconfirm camera and scan references. Preserve payloads separately
    # from their original headers when constructing a different schedule.
    paths = {case: f"data/{r['trace']}/records/{case}.json.gz" for case, r in reports.items()}
    verify(root, paths.values(), PORTALS)
    result = {}
    for case, path in paths.items():
        raw = packed(root / path)
        photo = raw["pictures"]["valid"]
        report = reports[case]
        assert raw["judgments"]["valid"] == report["judgment"]
        assert digest(photo) == report["frame"] and len(photo["frames"]) == 8
        captures = {
            "panorama": digest(
                [[f[k] for k in ("angle", "image", "depth")] for f in photo["frames"]]
            )
        }
        for key, name, ref in zip(("receiver", "observer"), "CD", report["scans"], strict=True):
            assert digest(raw[key]) == ref
            pairs = raw[key]["pairs"]
            assert [[s["header_ns"] for s in pair] for pair in pairs] == [
                [100 * MS, 117 * MS],
                [225 * MS, 242 * MS],
            ]
            captures[name] = [
                [digest([s["side"], s["healthy"], s["points"]]) for s in pair] for pair in pairs
            ]
        result[case] = captures
    return result


def timing(root, reports):
    result = {}
    for label in ("timing", "wakeup"):
        for row in rows(root / f"data/{label}/records.jsonl"):
            seed, unit, view = row["case"].split("-")
            case, mode = row["case"], row["mode"]
            key = row.get("arm", mode), case
            tag = label if label == "timing" else label + "-" + row["arm"]
            assert row["slot"] == digest([[row["dataset"], int(seed), unit, view], tag, mode])
            assert row["geometry"] == reports[case]["judgment"]["reason"]
            assert row["dataset"] == reports[case]["trace"]
            assert key not in result
            result[key] = row
    assert set(result) == {
        (arm, case)
        for arm in ("original", "pipelined", "sleep", "early_wakeup")
        for case in reports
    }
    return result


def outcomes(root, reports, timing):
    """Load downstream labels only after the receiver has answered."""
    folder = root / "data/metered"
    scores = {}
    for score, run in zip(
        rows(folder / "outcomes.jsonl"), packed(folder / "runs.json.gz"), strict=True
    ):
        case, arm, gap = score["pair"], score["arm"], score["gap"]
        row = timing[arm, case]
        assert score["id"] == run["id"] == digest(run["config"])[:32]
        assert run["base"] == case and run["config"]["discontinuous"] is gap
        assert score["timing"] == run["config"]["cost_trace"] == digest(row)
        for old, new in [
            ("owner", "claims"),
            ("decision", "verdict"),
            ("orders", "completed"),
            ("cycle", "cycle"),
            ("whole", "full"),
        ]:
            assert score[old] == run[new]
        events = {e["event"]: e for e in run["events"]}
        assert len(events) == len(run["events"])
        obs = events["observe"]
        receipt = obs["receipt"]
        b = receipt["origin"]
        assert receipt["issued_ns"] == obs["tick"] * 1000 * MS == b + 300 * MS
        assert receipt["clock"] == score["timing"] and receipt["evidence"] == digest(
            reports[case]
        )
        assert (
            receipt["at"] == b + row["check_start"]
            and receipt["effective_at"] == b + row["check_end"]
        )
        assert (
            receipt["deadline"] == b + row["expiry"]
            and not receipt["motion"]
            and not receipt["clearance"]
        )
        assert receipt["hold_gap_ns"] == (b + 280 * MS if gap else None)
        hold = not gap and 0 < 300 * MS - row["check_end"] < 80 * MS
        assert receipt["independent_hold"] is hold
        assert score["accepted"] is row["result"]
        assert score["whole"] is (row["result"] and hold)
        reason = (
            "seen" if score["whole"] else "continuity_unknown" if gap else row["late_reason"]
        )
        assert score["decision"] == receipt["reason"] == reason
        assert receipt["seen"] is score["whole"] and receipt["late"] is (not row["result"])
        # read_used is a simulated commitment to exchange, not a device write.
        job = run["config"]["unit"] + ".1"
        uses = [t for t, j, phase, *_ in run["commitments"] if j == job and phase == "exchange"]
        assert uses == ([obs["tick"]] if score["whole"] else [])
        assert run["read_used"] == (uses[0] if uses else None)
        assert (
            run["answer"] == run["read_used"]
            and (run["read_source"] == "peer") == score["whole"]
        )
        assert (
            score["orders"]
            == len(run["products"])
            == sum(k.startswith("cnc") for k in run["finished"])
        )
        assert (
            score["whole"] is (score["orders"] == 2) and bool(score["owner"]) != score["whole"]
        )
        if not score["whole"]:
            assert (
                events["retain"]["owners"] == score["owner"] and job in score["owner"].values()
            )
        assert all(x not in score["owner"] for x in events["depart"]["claim"])
        end = events["return_witness"]
        slot = end["slot"]
        assert slot["source"] == "synthetic.return_witness" and slot["member"] == "D"
        assert (
            slot["scope"] == events["depart"]["request"]
            and slot["route"] == events["depart"]["route"]
        )
        assert all(slot[k] is True for k in ("queue_empty", "unoccupied", "stopped"))
        assert (
            end["accepted"]
            and end["tick"] == run["return_verified"]
            and run["donor"] == "returned"
        )
        key = arm, case, gap
        assert key not in scores
        scores[key] = score
    assert len(scores) == 855
    return scores
