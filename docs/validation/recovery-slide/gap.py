"""Supplementary single-rectangle counterfactual; no new sampling or fitting."""
import json
from pathlib import Path
import runpy
import sys
from collections import Counter

a = runpy.run_path(str(Path(__file__).resolve().with_name("audit.py")))
require = a["require"]


def affected(cmd):
    return cmd is not None and -45 <= cmd[0] <= -15 and -8 <= cmd[1] <= 22


def main(directory):
    rows = [r for r in a["R"]["read_lines"](directory / "episodes.jsonl")
            if r["group"] == "new.clean"]
    require(len(rows) == 24, "machine count")
    counts = {v:Counter() for v in ("v1","v2","v3")}
    matches = 0
    example = None
    for r in rows:
        evidence = sum((r[k] for k in ("base_fit","base_witness","prior","rows",
                                       "prior_witness","witness")), [])
        same = not any(affected(q[:2]) for q in evidence)
        matches += same
        if not same:
            continue
        for i,t in enumerate(r["targets"]):
            for v in counts:
                e=t[v]; cmd=e["command"]
                pos=e["position"]
                if cmd is None:
                    continue
                altered = [pos[0]+12,pos[1]] if affected(cmd) else pos
                success = max(abs(x-y) for x,y in zip(altered,t["target"])) <= 4
                if e["outcome"] == "success" and not success:
                    counts[v]["regressed"] += 1
                    counts[v][r["robot"]] += 1
                    if v == "v3" and example is None:
                        example = dict(robot=r["robot"],index=i,target=t["target"],
                                       command=cmd,original_position=pos,changed_position=altered)
    require(matches == len(rows), "observations differ; counterfactual not identifiable")
    return dict(scope="supplementary counterfactual only", identical_machines=matches,
                methods={v:dict(regressed=c["regressed"],
                         machines=sum(k.startswith("recovery.") for k in c))
                         for v,c in counts.items()}, example=example)


if __name__ == "__main__":
    if len(sys.argv)!=2:
        sys.exit("usage: gap.py RESULT_DIRECTORY")
    print(json.dumps(main(Path(sys.argv[1])),indent=2))
