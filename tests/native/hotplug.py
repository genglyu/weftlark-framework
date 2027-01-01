"""Build a downstream app outside the checkout, then install external processes.

Audit the observed catalog, membership and writer records independently. This
bench never connects to a device. Use --save with a fresh directory for logs.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from examples.lifecycle_peer import identity, membership, unique, use
from weftlark.capability import resolve

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "examples/hotplug"
SCOPE = dict(
    membership="1", world="simulation", run="cell", owner="lab", clock="sim", clock_epoch=1
)


def fingerprint(paths):
    return identity(
        {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    )


def source():
    return fingerprint(
        [
            ROOT / "Cargo.toml",
            ROOT / "Cargo.lock",
            *ROOT.glob("src/**/*.rs"),
            *ROOT.glob("crates/**/*.rs"),
            *ROOT.glob("crates/*/Cargo.toml"),
            *APP.glob("src/**/*.rs"),
            *APP.glob("*.py"),
            APP / "Cargo.toml",
            APP / "Cargo.lock",
        ]
    )


def audit(trace):
    time = 0
    events, expected = [], []
    bound, requests, positions = {}, {}, {}
    writes = Counter()
    reviews = []
    domain = identity(SCOPE)
    frames = []

    def event(fields, code="ok", retired=()):
        events.append(dict(scope=domain, at_ns=str(time), **fields))
        expected.append((code, list(retired)))

    for raw in trace.read_text().splitlines():
        pair = json.loads(raw, object_pairs_hook=unique)
        e, r = pair["input"], pair["reply"]
        op = e["op"]
        if op == "tick":
            time = int(e["at_ns"])
            event({"op": "tick"}, r["code"], r["retired"])
        elif op == "join":
            name = e["member"]
            manifest = identity({"offers": {name: e["offer"]}})
            event(
                dict(
                    op=op,
                    member=name,
                    incarnation=e["incarnation"],
                    manifest=manifest,
                    until_ns=e["until_ns"],
                )
            )
        elif op == "bind" and r["code"] == "ok":
            plan = resolve(r["catalog"])
            assert plan["plan"] == r["plan"] and plan["plan_id"] == r["selection"]["plan"]
            providers = {x["provider"] for x in plan["plan"]["steps"]}
            assert providers == set(r["selection"]["members"])
            claims = {
                k for name in providers for k in r["catalog"]["offers"][name]["resources"]
            }
            assert sorted(claims) == r["selection"]["claims"]
            assert e["job"] == r["selection"]["job"] and r["pin"] == identity(r["selection"])
            bound[e["job"]] = r
            event(dict(op=op, selection=r["selection"]))
        elif op in ("check", "retire", "leave", "drain", "renew"):
            event(e, r["code"], r["retired"])
        elif op in ("sample", "apply"):
            job, member = e["job"], e["member"]
            pin = bound[job]["pin"]
            event(
                dict(op="check", job=job, pin=pin),
                "retiring" if r["code"] == "retiring" else "ok",
            )
            if op == "sample":
                q = r["request"]
                assert q["job"] == job and q["member"] == member and q["membership"] == pin
                assert q["position_mm"] == positions.get(member, 0)
                requests[identity(q)] = q
                positions.setdefault(member, q["position_mm"])
            if "history" in r:
                h = r["history"]
                q = requests.pop(e["reply"]["request"])
                assert (
                    q["seq"] == h["intent"]["seq"]
                    and q["membership"] == h["intent"]["membership"] == pin
                )
                assert (
                    q["incarnation"] == h["intent"]["epoch"]
                    and q["member"] == h["intent"]["member"] == member
                )
                assert h["intent"]["plan_until_ns"] == bound[job]["plan"]["until_ns"]
                assert h["intent"]["plan"] == bound[job]["selection"]["plan"]
                assert h["intent"]["generation"] == q["generation"]
                assert h["intent"]["task"] == q["job"] == job
                assert h["intent"]["resource"] == "motor." + member
                assert h["intent"]["action"] == identity([e["reply"]["delta_mm"]])
                decision = use(h)
                assert r["audit"] == decision
                assert decision["first"]["reason"] == r["code"]
                reviews.append(h)
                assert decision["actual"]["reason"] in ("confirmed", "withheld")
                if decision["actual"]["state"] == "written":
                    writes[job] += 1
                    positions[member] = q["position_mm"] + e["reply"]["delta_mm"]
                assert r["state"]["position_mm"] == positions.get(member, 0)
            if r.get("stop"):
                event(dict(op="retire", job=job, pin=pin), retired=[job])
        elif op == "survey":
            event(
                dict(e, op="release", sampled_ns=str(time), until_ns=str(time + 1)),
                r["code"],
                r["retired"],
            )
        elif op == "hello":
            assert r["directory"] == domain
        elif op == "state":
            for axis in r["axes"]:
                assert axis["position_mm"] == positions.get(axis["member"], 0)
        elif op not in ("bind", "owner"):
            raise AssertionError(f"Unexpected operation {op}")
        frames.append(
            dict(
                **pair,
                at_ns=str(time),
                through=len(events),
                attempts=len(reviews),
                request_id=identity(r["request"]) if "request" in r else None,
                writes=dict(writes),
            )
        )

    record = {"scope": SCOPE, "events": events}
    snapshots = [dict(available={}, active=[], retiring=[], held={})]
    directory = membership(record, snapshots=snapshots)
    for want, reply in zip(expected, directory["results"], strict=True):
        assert want == (reply["code"], reply["retired"]), (want, reply)
    for frame in frames:
        frame["directory"] = snapshots[frame["through"]]
        e, r = frame["input"], frame["reply"]
        if e["op"] == "owner":
            assert frame["directory"]["held"].get(e["resource"]) == r["owner"]
    assert frames[0]["reply"]["pid"] == frames[-1]["reply"]["pid"]
    assert not directory["active"] and directory["retiring"] == ["independent"]
    assert directory["held"] == {"motor.C": "independent"}
    assert positions == {"A": 6, "B": 6, "spare": 6, "C": 3}
    assert writes == {"transfer": 1, "new": 4, "independent": 3, "resume": 2}
    return (
        dict(
            catalogs=len(bound),
            membership_events=len(events),
            use_records=len(reviews),
            writes=dict(writes),
            positions_mm=positions,
            held=directory["held"],
        ),
        record,
        reviews,
        frames,
    )


def run(save):
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
    before = source()
    with tempfile.TemporaryDirectory(prefix="weftlark-user-") as tmp:
        client = Path(tmp)
        manifest = (APP / "Cargo.toml").read_text()
        for suffix in ("", "/crates/wire"):
            manifest = manifest.replace('"../..' + suffix + '"', json.dumps(str(ROOT) + suffix))
        (client / "Cargo.toml").write_text(manifest)
        shutil.copy(APP / "Cargo.lock", client)
        shutil.copytree(APP / "src", client / "src")
        subprocess.run(
            [
                "cargo",
                "build",
                "--bins",
                "--locked",
                "--release",
                "--manifest-path",
                str(client / "Cargo.toml"),
                "--target-dir",
                str(target),
            ],
            cwd=ROOT,
            check=True,
        )
        exe = target / "release/example-cell"
        executable = hashlib.sha256(exe.read_bytes()).hexdigest()
        # No policy script was present in the new app at build time.
        for path in APP.glob("*.py"):
            shutil.copy(path, client)
        ports = Path(shutil.copy(ROOT / "protocol/guides/extensions-ports.json", client))
        trace = client / "trace.jsonl"
        result = subprocess.run(
            [
                sys.executable,
                "-ESB",
                "run.py",
                str(exe),
                ports.name,
                "--trace",
                str(trace),
            ],
            cwd=client,
            check=True,
            stdout=subprocess.PIPE,
            timeout=30,
        )
        summary = json.loads(result.stdout)
        assert before == source() and executable == hashlib.sha256(exe.read_bytes()).hexdigest()
        summary["source"] = before
        summary["audit"], record, histories, frames = audit(trace)
        assert len(frames) == summary["calls"]
        report = (ROOT / "tools/hotplug.html").read_text(encoding="utf-8")
        assert report.count("<!--FRAMES-->") == 1
        if save is not None:
            save.mkdir(parents=True, exist_ok=False)
            shutil.copy(trace, save)
            (save / "membership.json").write_text(json.dumps(record, indent=2) + "\n")
            (save / "usage.jsonl").write_text("".join(json.dumps(h) + "\n" for h in histories))
            (save / "summary.json").write_text(
                json.dumps(summary, sort_keys=True, indent=2) + "\n"
            )
            data = json.dumps(frames, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
            (save / "flow.html").write_text(report.replace("<!--FRAMES-->", data), encoding="utf-8")
        print(json.dumps(summary["audit"], sort_keys=True))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", type=Path)
    run(parser.parse_args().save)
