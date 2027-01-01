"""Read-only paired prefix analysis. Does not alter or execute a task policy."""

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_evidence import forecast


def rows(directory):
    with (directory / "runs.jsonl").open() as f:
        return [json.loads(line) for line in f if line.strip()]


def longest(request, response):
    if request is None or response is None:
        return "no_proposal"
    # Keep the proposed force, speed and required threshold fixed. Exposure
    # cannot exceed this proposal's remaining distance to the station.
    old = request["prior"]
    prior = None if old is None else (old["mu"], abs(request["x"] - old["x"]))
    limit = abs(request["station"] - request["x"])
    required = response["required_ppm"]

    def covered(n):
        b = forecast(request["mu"], prior, n)
        return b is not None and b[0] >= required

    if not covered(0):
        return None
    lo, hi = 0, limit
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if covered(mid):
            lo = mid
        else:
            hi = mid - 1
    assert covered(lo) and (lo == limit or not covered(lo + 1))
    return lo


def summarize(values):
    bins = {"no_proposal": 0, "None_": 0, "zero": 0, "one_to_four": 0, "five_to_nine": 0, "ten_or_more": 0}
    numeric = []
    for value in values:
        if value == "no_proposal":
            bins["no_proposal"] += 1
        elif value is None:
            bins["None_"] += 1
        else:
            numeric.append(value)
            key = (
                "zero"
                if value == 0
                else "one_to_four"
                if value <= 4
                else "five_to_nine"
                if value <= 9
                else "ten_or_more"
            )
            bins[key] += 1
    bins["None"] = bins.pop("None_")
    return {
        "n": len(values),
        "bins": bins,
        "range_mm": [min(numeric), max(numeric)] if numeric else None,
        "median_mm": statistics.median(numeric) if numeric else None,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("c_directory", type=Path)
    p.add_argument("baseline_directory", type=Path)
    a = p.parse_args()
    c = {}
    for row in rows(a.c_directory):
        if row["arm"] == "C":
            key = row["seed"], row["id"]
            if key in c:
                raise ValueError("duplicate C record")
            c[key] = row
    baseline = {}
    for row in rows(a.baseline_directory):
        if row.get("bucket") != "no_transport":
            continue
        key = row["seed"], row["id"]
        if key in baseline or key not in c:
            raise ValueError("duplicate or unmatched baseline")
        baseline[key] = row
    result = {}
    for seed in sorted({k[0] for k in baseline}):
        groups = {"paired_loss": [], "ungated_drop": []}
        for key, b in baseline.items():
            if key[0] != seed:
                continue
            r = c[key]
            # Validate the bucket against the recorded first attempt itself.
            if any(s["action"]["op"] == "carry" for s in r["prior"]):
                raise ValueError("unexpected earlier transport")
            ungated = b["ungated"]
            loss = ungated["success"] and not r["goal"]
            if (b["paired"] == "regressed") != loss:
                raise ValueError("paired outcome mismatch")
            dropped = any(s["result"]["status"] == "dropped" for s in ungated["steps"])
            value = longest(r["request"], r["response"])
            if loss:
                groups["paired_loss"].append(value)
            if dropped:
                groups["ungated_drop"].append(value)
        result[str(seed)] = {name: summarize(v) for name, v in groups.items()}
    print(
        json.dumps(
            {
                "scope": "Integer exposure from zero to the fixed route length. "
                "None means even zero is not covered; no_proposal is separate. "
                "Ungated drops are in the same no-first-transport bucket. "
                "Medians and ranges exclude None and no_proposal.",
                "seeds": result,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
