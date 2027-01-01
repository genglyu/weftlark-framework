"""Post-score fallback comparison. Frozen proposals only, no fitting or new probes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local import Coverage, machine, position


def contradictory(predictions, readings):
    if len(predictions) != len(readings):
        return True
    return any(p is not None and any(p[i] is not None and r[i+2] is not None
               and abs(p[i] - r[i+2]) > 4 for i in (0, 1))
               for p, r in zip(predictions, readings))


def choose(row, target, *, contract_confirmed):
    if target["v3"]["command"] is not None or target["v3"]["outcome"] != "unknown":
        return None, "ineligible"
    if row["gate"] not in ("accept", "unknown"):
        return None, "contradiction"
    if (contradictory(row["wp"], row["witness"]) or
            contradictory(row["op"], row["base_witness"])):
        return None, "contradiction"
    reads = row["rows"]
    original = Coverage.build(row["base_fit"], reads, contract_confirmed=contract_confirmed)
    veto = Coverage.build(row["base_fit"], reads + row["witness"], contract_confirmed=contract_confirmed)
    for q, label in ((target["v1"]["command"], "v1"), (target["local"]["spent"], "local")):
        if original.check(q, target["target"]) == "supported" and veto.check(q, target["target"]) == "supported":
            return q, label
    return None, "unsupported"


def score(path, *, contract_confirmed):
    raw = path.read_bytes()
    groups = {}
    missing_parameters = {}
    for line in raw.splitlines():
        row = json.loads(line)
        group, name = row["group"], row["robot"]
        model = machine(name)
        counts = Counter()
        missing_parameters.setdefault(group, []).extend([name] if row["params"] is None else [])
        for t in row["targets"]:
            counts["targets"] += 1
            old_success = t["v1"]["outcome"] == "success"
            before = t["v3"]["outcome"] == "success"
            q, reason = choose(row, t, contract_confirmed=contract_confirmed)
            counts["fallback_"+reason] += 1
            success = before
            if q is not None:
                pos, affected = position(model, group, name, q)
                success = max(abs(a-b) for a,b in zip(pos,t["target"])) <= 4
                counts["fallback_affected"] += affected
                counts["fallback_failed"] += not success
                counts["fallback_success"] += success
            counts["success"] += success
            counts["v1_success"] += old_success
            counts["v3_success"] += before
            counts["recovered_v3"] += success and not before
            counts["regressed_v1"] += old_success and not success
            counts["unserved"] += not success and q is None and t["v3"]["command"] is None
        if name in groups.setdefault(group, {}):
            raise ValueError("duplicate robot")
        groups[group][name] = dict(counts)
    expected = {"replay.shifted":36,"replay.clean":36,"new.clean":24,
                "new.shifted":24,"new.varied":24,"new.remote":24}
    if {k:len(v) for k,v in groups.items()} != expected:
        raise ValueError("incomplete groups")
    keys = ("targets","fallback_v1","fallback_local","fallback_ineligible",
            "fallback_contradiction","fallback_unsupported","fallback_affected","fallback_failed",
            "fallback_success","success","v1_success","v3_success","recovered_v3","regressed_v1","unserved")
    totals = {g:{k:sum(r.get(k,0) for r in robots.values()) for k in keys}
              for g,robots in groups.items()}
    return dict(input_sha256=hashlib.sha256(raw).hexdigest(), totals=totals, machines=groups,
                no_complete_parameters=missing_parameters,
                scope="Post-score design; same frozen episodes, no new blind evidence. "
                      "V3 outputs unchanged; fallback requires both pre-witness and witness checks.")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("results",type=Path)
    p.add_argument("--unconfirmed", action="store_true")
    args = p.parse_args()
    print(json.dumps(score(args.results/"episodes.jsonl", contract_confirmed=not args.unconfirmed),
                     indent=2, sort_keys=True))
