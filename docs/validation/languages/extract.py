"""Extract decisions through the first request, separate from learning probes."""

import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

from weftlark.sim.qualification import candidate

CASES = {"nominal.retained", "medium.retained", "heavy.retained", "shift.retained"}


def record(batch, row):
    with gzip.open(batch / "records" / (row["run"] + ".json.gz")) as fp:
        r = json.load(fp)
    assert r["case"] == row["case"] and r["setup"]["run"] == row["run"]
    assert r["engine"] == row["engine"] and str(r["seed"] or "") == row["seed"]
    return r


def inspect_candidates(batch, rows):
    # Perturb the in-memory discovery trace only. These probes do not qualify a new skill.
    r = record(batch, next(row for row in rows if row["case"] == "discovery"))
    assert candidate(r).trigger_um == 8580
    frames = r["path"]
    assert frames[13]["t_ns"] == 140_000_000 and frames[19]["t_ns"] == 200_000_000
    frames[13]["readings"]["encoder"] += 100
    assert candidate(r).trigger_um == 8480
    frames[13]["readings"]["encoder"] -= 100
    for i in range(20, 23):
        frames[i]["command"] = frames[i - 1]["command"] + 600
    try:
        candidate(r)
    except ValueError as error:
        assert "known local step" in str(error)
    else:
        raise AssertionError("accepted an unknown program")
    candidates = [
        candidate(record(batch, row)) for row in rows if row["case"] == "heavy.review"
    ]
    thresholds = {h.trigger_um for h in candidates}
    assert len(candidates) == 72 and {h.program for h in candidates} == {"gentle"}
    print(
        "guided thresholds (count, min, max)", len(thresholds), min(thresholds), max(thresholds)
    )


def extract(p):
    data, expected = [], []
    cases, engines, configs = Counter(), Counter(), set()
    switches, requests = 0, 0
    with (p / "trials.csv").open() as fd:
        rows = list(csv.DictReader(fd))
    inspect_candidates(p, rows)
    for row in rows:
        if row["seed"] and row["case"] in CASES:
            r = record(p, row)
            cases[row["case"]] += 1
            engines[row["engine"]] += 1
            configs.add((row["case"], row["engine"], row["dt_ns"], row["seed"]))
            assert r["setup"]["habit"] == dict(
                initial="normal", program="gentle", trigger_um=8580
            )
            data.append(-1000000)
            expected.append(0)
            act = r["activation"]
            switches += int(act is not None)
            saw_ask = False
            for j, (packet, reply) in enumerate(r["events"]):
                e = packet["event"]
                if e["op"] != "observe" or reply["result"]["phase"] != "running":
                    continue
                nxt = r["events"][j + 1][0]["event"]
                x = e["values"][0]
                assert type(x) is int and -500000 < x < 500000
                data.append(x)
                if nxt["op"] == "ask":
                    assert nxt["reason"] == "tracking_lag"
                    expected.append(-1)
                    requests += 1
                    saw_ask = True
                    break
                assert nxt["op"] == "propose", (row["run"], j, e, nxt)
                expected.append(
                    2 * nxt["values"][0]
                    + int(act is not None and int(e["at_ns"]) >= act["at_ns"])
                )
            assert bool(int(row["requests"])) == saw_ask
    print(
        cases,
        engines,
        len(configs),
        len(data) - sum(cases.values()),
        switches,
        requests,
        flush=True,
    )
    assert len(configs) == 288 and set(cases.values()) == {72}
    assert engines == {"mujoco": 144, "physx": 144}
    return data, expected


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    Path("data.json").write_text(json.dumps(extract(Path(sys.argv[1]))))
