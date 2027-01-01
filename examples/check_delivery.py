"""Read frozen SLAM summaries, replay only timing in synthetic Use 1 records.

No SLAM code is loaded. We have receipt times, not writes, clock mappings or
measured transport bounds. All other inputs come from the protocol fixture.
"""

import csv
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

from examples.lifecycle_peer import identity, use
from protocol.conformance import read

FILES = {
    "diagnostics/delivery/boundary.csv": "3e1d88209a7a6e12af4312fac6dea3e493b48485dd896dd83bc80d0343b57bd6",
    "diagnostics/delivery/delivery.csv": "d80aebcf8b97e8ea48ea8d617d7205ef70b4491dfaaaac26d31b09d0c1d983ea",
    "logs/timing-rerun/delivery-delivery.csv": "ff5692e60ebd1e22d62475aa72c32022c1db0663eafd6b43821e75686828f305",
    "logs/rebuilt.log": "e023b411b2881eb53c7d12b2d3b24ce4216354e29f2f6d8ddc6c405fbc34454d",
}
COSTS = (0, 1_000_000, 2_000_000, None)


def read_inputs(root):
    for name, expected in FILES.items():
        data = (root / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"archive changed: {name}")
        text = data.decode()
        if name.endswith(".csv"):
            yield list(csv.DictReader(io.StringIO(text)))
        else:
            yield json.JSONDecoder().raw_decode(text[text.index('{\n "checks"') :])[0]["clock"]


def check(root, binary):
    boundary, original, repeat, rebuilt = read_inputs(root)
    assert all(
        (r["heading_open"] == "True") == (24 * int(r["delay_ns"]) < 10**9) for r in boundary
    )
    assert {int(r["delay_ns"]) for r in boundary} >= {41666666, 41666667}
    out = {
        "sha256": FILES,
        "pose_boundary_rows": len(boundary),
        "rows": [],
        "summary_only": {
            key: rebuilt["delivery_" + key] for key in ("n", "consumed", "recheck_disagrees")
        },
    }
    packets, expected = [], []
    for batch in (original, repeat):
        accepted = [r for r in batch if r["allowed"] == "True"]
        rejected = 0
        opportunities = {str(cost) if cost is not None else "unknown": 0 for cost in COSTS}
        for row in accepted:
            origin = int(row["snapshot"])
            elapsed = int(row["checked"]) - origin
            assert (
                elapsed == int(row["elapsed"])
                and 0 <= elapsed < int(row["due"]) - origin == 80_000_000
            )
            assert (24 * elapsed < 10**9) == (row["reassessment"] == "OK")
            rejected += row["reassessment"] != "OK"
            for cost in COSTS:
                packet = read("profiles/execution/use-v1-cases.json")["sample"]
                packet.update(actual=None, watch=[])
                # Isolate the entry predicate. Keep C3 coverage but make the
                # synthetic continuous channel long enough not to limit entry.
                packet["intent"]["requirements"]["space"]["ttl_ns"] = "90000000"
                packet["first"]["facts"]["space"]["until_ns"] = "90000000"
                packet["first"].update(
                    at_ns=str(elapsed),
                    bound_ns=None if cost is None else str(cost),
                    current=identity(packet["intent"]),
                )
                decision = use(packet)
                assert decision["actual"]["state"] == "unknown" and decision["first"]["open"]
                if cost is None:
                    assert decision["first"]["reason"] == "unbounded"
                else:
                    assert (decision["first"]["verdict"] == "pass") == (
                        24 * (elapsed + cost) < 10**9
                    )
                key = str(cost) if cost is not None else "unknown"
                opportunities[key] += decision["first"]["verdict"] == "pass"
                expected.append(decision)
                packets.append(json.dumps(packet))
        out["rows"].append(
            dict(
                n=len(batch),
                consumed=len(accepted),
                recheck_disagrees=rejected,
                possible_by_bound_ns=opportunities,
            )
        )
    proc = subprocess.run(
        [binary], input="\n".join(packets) + "\n", capture_output=True, text=True, check=True
    )
    assert [json.loads(line) for line in proc.stdout.splitlines()] == expected
    out.update(synthetic_cases=len(expected), actual_writes_observed=None)
    return out


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1]), sys.argv[2]), indent=2, sort_keys=True))
