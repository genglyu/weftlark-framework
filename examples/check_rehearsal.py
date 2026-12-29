"""Offline replay of model queries and execution events. No physics or device access."""

import argparse
import csv
import gzip
from pathlib import Path

from weftlark.lock import Archive, canonical, parse, require
from weftlark.sim.audit import audit
from weftlark.sim.gate import DEADLINE_NS, GOAL

from . import default_adapter
from .check_rail import replay
from .rehearsal import inspect_forecasts


def table(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def inspect(path, native):
    archive = Archive(path / "objects")
    rows = table(path / "runs.csv")
    seen = set()
    queries = []
    for row in rows:
        record = parse(gzip.decompress(archive.read(row["evidence"])))
        s = record["setup"]
        require(s["run"] == row["run"] and s["run"] not in seen, "wrong_run")
        seen.add(s["run"])
        pin = record["pin"]
        binding = parse(archive.read(pin))
        release = parse(archive.read(record["release"]))
        installed = {
            k: archive.read(key) if key else None
            for k, key in (release["artifacts"] | binding["artifacts"]).items()
        }
        verified = archive.inspect(pin, installed)
        require(
            verified["release"] == release
            and binding["run"] == s["run"]
            and binding["world"] == "simulation"
            and binding["configure"] == record["events"][0][0]["event"],
            "wrong_binding",
        )
        planned = record["planning"] is not None
        scenario = {k: s[k] for k in ("fixture", "fault", "monitor")}
        scenario.update(
            plan=planned,
            initial=None if planned else s["initial"]["name"],
            goal=GOAL,
            deadline_ns=DEADLINE_NS,
        )
        require(
            parse(installed["scenario"]) == scenario
            and parse(installed["calibration"]) == s["instruments"],
            "wrong_fixture",
        )
        memory = installed["memory"]
        require((parse(memory) if memory else None) == s["habit"], "wrong_memory")
        model = parse(installed["model"])
        for manifest in (
            model["source"],
            parse(installed["plant"])["source"],
            parse(installed["runtime"]),
            parse(installed["planner"]),
        ):
            for ref in manifest.values():
                archive.read(ref)
        audit(record)
        replay(native, s["run"], record["events"])
        queries.extend(inspect_forecasts(archive, pin, record))
        got = dict(
            plant=parse(installed["plant"])["implementation"]["engine"],
            model=model["backend"]["engine"],
            drag=s["fixture"]["drag"],
            revision=binding["configure"]["revision"],
            plans=int(record["planning"] is not None),
            requests=record["requests"],
            advice=len(record["changes"]),
            queries=len(record["batches"]),
            local=bool(record["activation"]),
            initial=s["initial"]["name"],
            final=record["final_program"],
            writes=record["writes"],
            cause=record["result"]["cause"],
            result=record["result"]["outcome"],
            physical=record["truth"]["passed"],
        )
        require(all(row[k] == str(v) for k, v in got.items()), "wrong_summary")
    expected = table(path / "predictions.csv")
    actual = [{k: str(v) if v is not None else "" for k, v in row.items()} for row in queries]
    require(canonical(actual) == canonical(expected), "wrong_forecasts")
    if (path / "summary.json").is_file():
        summary = parse((path / "summary.json").read_bytes())
        review = parse(archive.read(summary["review"]))
        change = parse(archive.read(review["change"]))
        stored = {r["run"]: r["evidence"] for r in rows}
        paired = [t[k] for t in review["trials"] for k in ("before", "after")]
        for obs in change["practice"] + paired + [summary["restart"], summary["restored"]]:
            require(stored.pop(obs["run"]) == obs["evidence"], "wrong_pair")
        require(not stored, "missing_pair")
        for k in ("promote", "rollback"):
            selection = parse(archive.read(summary[k]))
            require(
                selection["release_id"] == summary["candidate" if k == "promote" else "base"],
                "wrong_selection",
            )
        report = parse(archive.read(review["report"]))
        require(all(summary[k] == v for k, v in report.items()), "wrong_report")
    return len(rows), len(queries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--native", type=Path, default=default_adapter())
    args = parser.parse_args()
    count, queries = inspect(args.path, args.native.resolve(strict=True))
    print(f"{count} execution records and {queries} forecast batches verified")
