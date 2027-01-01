"""Practice material from the archived programs. Each policy sees one public ctx."""

import copy
import json
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recovery-revision"))
import lab_revise as material
from lab_revise import lab, lab_score
from review import check, evaluate

HERE = Path(__file__).resolve().parent
REV = Path(material.__file__).resolve().parent
OLD = {
    "v3": lab.LAB / "policy_v3.py",
    "c": material.C,
    **{k: REV / k / "final.py" for k in "pqr"},
}
API = HERE.parent / "recovery-discovery/api.md"
HELD = {20270302: ["B106"], 20270411: ["B110"], 20270927: ["B100", "B110", "B111", "B115"]}
TWIN = (20271221, "B058")


def read(path):
    return json.loads(path.read_text())


def observations(case, steps):
    """Last physical effect followed by two fresh, separately paid observations."""
    physical = [i for i, s in enumerate(steps) if s["action"]["op"] not in ("observe", "stop")]
    if not physical:
        return False, False
    k = physical[-1]
    if steps[k]["action"]["op"] != "place" or steps[k]["result"]["status"] != "placed":
        return False, False
    values = {}
    for s in steps[k + 1 :]:
        a, r = s["action"], s["result"]
        if (
            a["op"] != "observe"
            or r["status"] != "ok"
            or r.get("view") != a["view"]
            or s["cost"] != 1
            or s["sample_tick"] <= steps[k]["after"]["tick"]
        ):
            continue
        if a["view"] == "pose" and r["value"]["seq"] != s["sample_tick"]:
            continue
        values[a["view"]] = r["value"]
    m, p = values.get("motion", {}), values.get("pose", {})
    return (
        m.get("held") is False and m.get("lifted") is False,
        p.get("confidence", 0) >= 0.8 and abs(p["x"] - case["context"]["station"]) <= 2,
    )


def exercise_cases():
    bench, study = lab.load()
    pins = read(REV / "pins.json")["versions"]
    for name, path in OLD.items():
        check(lab.sha(path), pins[name + "_final" if name in ("p", "q", "r") else name], name)
    p = bench.checked_policy(OLD["p"])
    items = material.training(bench, study)
    check(len(items), 32, "ordinary practice")
    # Add a pair of perturbations for each of six separate ordinary practice successes.
    candidates = [
        c
        for c in items
        if not c["baseline"]
        and c["world"]["decay"] == 0
        and evaluate(bench, c, p)["detail"]["covered_multileg"]
    ]
    if len(candidates) < 6:
        raise ValueError("expected at least six successful practice starts")
    for case in candidates[:6]:
        for rate in (0.002, 0.02):
            b = copy.deepcopy(case)
            b["world"]["decay"] = rate
            material.resolution.only_decay(case, b, rate)
            items.append(b)
    for seed, ids in HELD.items():
        for c in lab_score.initial_cases(bench, study, seed):
            if c["id"] in ids:
                check(evaluate(bench, c, p)["detail"]["held"], True, "historical custody")
                items.append(c)
    (pair,) = [
        e
        for e in material.generate(material.HOLDOUT, 32)["pairs"]
        if (e["seed"], e["source_id"]) == TWIN
    ]
    items.extend(pair["cases"])
    check(len(items), 52, "practice")
    random.Random(20280104).shuffle(items)
    return items


def public(bench, case, policy, i):
    result = evaluate(bench, case, policy)
    steps = result["live"]["result"]["steps"]
    d = result["detail"]
    m, x = observations(case, steps)
    trace = [
        dict(action=s["action"], result=s["result"], budget=s["after"]["budget"]) for s in steps
    ]
    score = dict(
        strict=d["delivered"],
        confirmed=d["new_delivery"] and m and x,
        done=case["mode"] == "done",
        holding=d["held"],
        dropped=d["dropped"],
        slipped=d["slipped"],
        misplaced=d["misplaced"],
        violations=d["violation"],
        budget_reject=d["budget_reject"],
        error=result["live"]["result"]["error"],
    )
    admission = [
        {k: r[k] for k in ("step", "action", "grade", "balance")} for r in result["admission"]
    ]
    return dict(
        id=f"T{i:02}", context=case["context"], trace=trace, admission=admission, score=score
    )


def export(cases, path, digest, folder):
    check(lab.sha(path), digest, path.name)
    bench, _ = lab.load()
    fn = bench.checked_policy(path)
    records = [public(bench, c, fn, i) for i, c in enumerate(cases, 1)]
    folder.mkdir(parents=True, exist_ok=False)
    output = folder / "records.json"
    lab.write(output, records)
    return lab.sha(output)


def feedback(private_path, path, digest, folder):
    return export(read(private_path), path, digest, folder)


def prepare(root):
    root.mkdir(parents=True, exist_ok=True)
    cases = exercise_cases()
    lab.write(root / "private.json", cases)
    room = root / "public"
    (room / "previous").mkdir(parents=True)
    for name, path in OLD.items():
        shutil.copyfile(path, room / "previous" / (name + ".py"))
        export(cases, path, lab.sha(path), room / "history" / name)
    for path in [API, HERE / "assignment.md"]:
        shutil.copyfile(path, room / path.name)
    return room


if __name__ == "__main__":
    print(prepare(Path(sys.argv[1])))
