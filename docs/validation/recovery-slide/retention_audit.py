"""Independent paired retention audit, using frozen results only."""
import json
from pathlib import Path
import runpy
import sys
from collections import Counter

A = runpy.run_path(str(Path(__file__).resolve().with_name("audit.py")))
R, OLD, require = A["R"], A["OLD"], A["require"]


def main(new, old):
    import hashlib
    require(hashlib.sha256((old / "episodes.jsonl").read_bytes()).hexdigest() == A["SHA"], "old digest")
    require((new / "candidate-sha256.txt").read_text().strip() ==
            "d088cd2fb520ccde1370d1d0b7f8aa0fd0d43886ddef9e57b2a2f2e8e801593b", "candidate digest")
    original = R["read_lines"](old / "episodes.jsonl")
    rows = R["read_lines"](new / "episodes.jsonl")
    frozen = {(r["group"],r["robot"]):r for r in original}
    groups = ("original.clean","original.changed","fresh.changed","fresh.negative")
    require(len(rows)==144, "count")
    report = {}
    expected = {}
    for g, group in enumerate(groups):
        c = Counter()
        loss = Counter()
        for i, row in enumerate(rows[g*36:(g+1)*36]):
            name = f"new.{i}" if g<2 else f"transfer.{i}"
            require((row["group"],row["robot"]) == (group,name), "identity")
            prior = frozen[group,name]
            require(row["base"] == prior["base"] and row["prior"] == prior["extra_fit"]
                    and row["base_fit"] == [q[:4] for q in prior["base_fit"]]
                    and row["base_witness"] == [q[:4] for q in prior["base_witness"]], "origin")
            condition = group.split(".")[1]
            for field,phase in (("rows","extra_fit"),("witness","extra_witness")):
                observed = row[field]
                require(observed == R["measure_many"](OLD["machine"](name),name,
                        [q[:2] for q in observed],condition,phase), "measurements")
            require(row["wp"] == [A["model_predict"](row["params"],q[:2]) for q in row["witness"]]
                    and row["op"] == [A["model_predict"](row["params"],q[:2])
                                      for q in row["base_witness"]], "witness predictions")
            require(row["gate"] == A["combine"](R["gate"](row["wp"],row["witness"]),
                    R["gate"](row["op"],row["base_witness"])), "gate")
            def pos(cmd):
                u,v=cmd
                x,y=OLD["truth"](OLD["machine"](name),u,v,"regular")
                hit=15<=u<=45 and 15<=v<=45
                if group.endswith("changed") and hit: x+=12
                if group.endswith("negative") and hit: x-=12
                return [x,y]
            require(len(row["targets"]) == len(prior["targets"]), "targets")
            machine_loss = False
            c["v3_probe_reads"] += len(row["rows"])
            c["v3_witness_reads"] += len(row["witness"])
            for j,t in enumerate(row["targets"]):
                orig = prior["targets"][j]
                require(t["target"] == orig["target"] and t["v1"] == orig["old"]
                        and t["v2"] == orig["new"], "paired origin")
                target=t["target"]
                for method in ("v1","v2","v3"):
                    e=t[method]; cmd=e["command"]
                    require(A["legal"](cmd), "command")
                    if cmd is None:
                        require(e["position"] is None and e["outcome"] in ("reject","unknown"), "unsent")
                    else:
                        p=pos(cmd)
                        require(e["position"]==p and e["outcome"]==
                                ("success" if max(abs(a-b) for a,b in zip(p,target))<=4 else "failure"), "truth")
                    if method=="v3":
                        require(e["predicted"] == A["model_predict"](row["params"],e["proposed"]), "prediction")
                v2=t["v2"]["outcome"]=="success"; v3=t["v3"]["outcome"]=="success"
                require(t["v2_success_retained"] == (v2 and v3)
                        and t["v2_success_lost"] == (v2 and not v3), "retention flags")
                old22 = group=="original.changed" and t["v1"]["outcome"]=="failure"
                require(t["original_22"] == old22, "original22 flag")
                if v2 and not v3:
                    machine_loss = True
                    loss["v2_lost_"+t["v3"]["outcome"]]+=1
                loss["v2_retained"]+=v2 and v3
                if group=="original.changed":
                    hit=t["v1"]["outcome"]=="failure"
                    loss[("original22_" if hit else "other410_")+t["v3"]["outcome"]]+=1
                c["targets"]+=1
                c["v3_"+t["v3"]["outcome"]] += 1
                c["v3_unissued"] += t["v3"]["command"] is None
                c["v3_issued_failure"] += t["v3"]["outcome"] == "failure"
                c["v2_success_retained"] += v2 and v3
                c["v2_success_lost"] += v2 and not v3
                if old22:
                    c["original22_"+t["v3"]["outcome"]] += 1
                pairs = {}
                for key in ("v1","v2"):
                    pairs[key+"_recovered"] = t[key]["outcome"] != "success" and v3
                    pairs[key+"_regressed"] = t[key]["outcome"] == "success" and not v3
                require(t["paired"] == pairs, "pair flags")
                c.update(pairs)
            c["machines"]+=1
            c["machines_with_v2_loss"] += machine_loss
        report[group]=dict(loss)
        expected[group]=dict(c)
    require(expected == R["read_json"](new / "summary.json"), "summary")
    return dict(summary=expected, losses=report)


if __name__ == "__main__":
    if len(sys.argv)!=3: sys.exit("usage: retention_audit.py NEW OLD")
    try: print(json.dumps(main(Path(sys.argv[1]),Path(sys.argv[2])),indent=2))
    except (ValueError,KeyError,TypeError,OSError) as e: sys.exit(str(e))
