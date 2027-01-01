"""Independent scoring of frozen local proposals. No author or bench execution."""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from examples.transfer_lab.coverage import Coverage


def machine(name):
    key = repr((731947, "machine", name)).encode()
    r = random.Random(int.from_bytes(hashlib.sha256(key).digest(), "big"))
    return (r.randint(82, 118), r.choice((-1, 1))*r.randint(10, 27),
            r.choice((-1, 1))*r.randint(10, 27), r.randint(82, 118),
            r.randint(-16, 16), r.randint(-16, 16))


def position(model, group, name, q):
    u, v = q
    a, b, c, d, e, f = model
    x, y = round(Fraction(a*u+b*v, 100)+e), round(Fraction(c*u+d*v, 100)+f)
    shift = 0
    if group.endswith(".shifted") and 22 <= u <= 52 and 22 <= v <= 52:
        shift = 12
    elif group == "new.varied":
        i = int(name.rsplit(".", 1)[1])
        if 8+i%14 <= u <= 38+7*i%22 and 9+5*i%15 <= v <= 40+11*i%20:
            shift = 12 if i%2 == 0 else -12
    elif group == "new.remote" and -45 <= u <= -15 and 18 <= v <= 48:
        shift = 12
    return (x+shift, y), bool(shift)


def score(directory):
    raw = (directory / "episodes.jsonl").read_bytes()
    totals = {}
    counts = Counter()
    seen = set()
    unseen_example = None
    for line in raw.splitlines():
        row = json.loads(line)
        group, name = row["group"], row["robot"]
        if (group, name) in seen or len(row["targets"]) != 32:
            raise ValueError("duplicate machine or incomplete targets")
        seen.add((group, name))
        counts[group] += 1
        model = machine(name)
        for stage, reads in (("stop", row["prior"]), ("cut", row["rows"][:8]), ("spent", row["rows"])):
            cov = Coverage.build(row["base_fit"], reads, contract_confirmed=True)
            methods = totals.setdefault(group, {}).setdefault(stage, {})
            for t in row["targets"]:
                goal = t["target"]
                old = t["v1"]["command"]
                proposal = t["local"][stage]
                baseline = False
                if old is not None:
                    pos, affected = position(model, group, name, old)
                    baseline = not affected and max(abs(a-b) for a,b in zip(pos,goal)) <= 4
                for label, q, guarded in (("proposal", proposal, False),
                                           ("limited_proposal", proposal, True),
                                           ("limited_v1", old, True),
                                           ("wait", None, False)):
                    c = methods.setdefault(label, Counter())
                    c["targets"] += 1
                    c["baseline_unaffected_success"] += baseline
                    verdict = cov.check(q, goal) if guarded else "supported" if q is not None else "no_proposal"
                    if verdict != "supported":
                        c["no_service"] += 1
                        c["reason_"+verdict] += 1
                        c["baseline_not_restored"] += baseline
                        continue
                    c["issued"] += 1
                    same = old is not None and tuple(q) == tuple(old)
                    c["issued_same_as_v1"] += same
                    c["issued_changed_from_v1"] += not same
                    pos, affected = position(model, group, name, q)
                    success = max(abs(a-b) for a,b in zip(pos,goal)) <= 4
                    if (guarded and success and unseen_example is None and
                            tuple(q) not in {tuple(r[:2]) for r in reads}):
                        shift = 12 if pos[0] >= goal[0] else -12
                        hypothetical = (pos[0]+shift, pos[1])
                        unseen_example = dict(group=group, robot=name, stage=stage,
                            command=q, target=goal, actual=pos,
                            hypothetical_second_singleton_shift=shift,
                            hypothetical_position=hypothetical,
                            hypothetical_error=max(abs(a-b) for a,b in zip(hypothetical,goal)))
                    c["affected"] += affected
                    c["success"] += success
                    c["failure"] += not success
                    c["affected_failure"] += affected and not success
                    if guarded:
                        c["supported_affected"] += affected
                        c["supported_error"] += not success
                    c["baseline_restored"] += baseline and success
                    c["baseline_not_restored"] += baseline and not success
                    c["recovered_other"] += not baseline and success
    expected = {"replay.shifted": 36, "replay.clean": 36, "new.clean": 24,
                "new.shifted": 24, "new.varied": 24, "new.remote": 24}
    if dict(counts) != expected:
        raise ValueError(f"incomplete groups: {counts}")
    for stages in totals.values():
        for methods in stages.values():
            for c in methods.values():
                for key in ("issued", "success", "failure", "affected", "affected_failure",
                            "supported_affected", "supported_error", "no_service",
                            "baseline_unaffected_success", "baseline_restored",
                            "baseline_not_restored", "recovered_other", "issued_same_as_v1",
                            "issued_changed_from_v1"):
                    c.setdefault(key, 0)
    return dict(unmeasured_supported_example=unseen_example, input_sha256=hashlib.sha256(raw).hexdigest(), groups=totals,
                scope="Conditional on single rectangular shift and stable bounded-noise affine contract. "
                      "Explicit sample reuse does not establish general safety.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("results", type=Path)
    print(json.dumps(score(p.parse_args().results), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
