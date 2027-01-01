import json
from pathlib import Path
import runpy
from collections import Counter, defaultdict
import sys
HERE = Path(__file__).resolve().parent
if len(sys.argv) != 2:
    sys.exit("usage: explain.py RESULT_DIRECTORY")
directory = Path(sys.argv[1])
a = runpy.run_path(str(HERE / "audit.py"))
a["require"]((directory / "candidate-sha256.txt").read_text().strip() == a["NEW_SHA"],
             "candidate digest")
rows = a["read_lines"](directory / "episodes.jsonl")
group = [r for r in rows if r["group"] == "original.changed"]
by_name = {r["robot"]:r for r in group}
result = []
unrestored = [(r["robot"], i) for r in group for i,e in enumerate(r["targets"])
              if e["old"]["outcome"] == "failure" and e["new"]["outcome"] != "success"]
for name, index in unrestored:
    row=by_name[name]
    target=row["targets"][index]["target"]
    params=row["params"]
    p=a["OLD"]["machine"](name)
    def err(q):
        return max(abs(x-y) for x,y in zip(q,target))
    def measure(cmd):
        pos=a["position"](p,*cmd,"changed")
        pred=a["revised_predict"](params,cmd)
        return (err(pos),err(pred),cmd,pos,pred)
    all_rows=[measure([u,v]) for u in range(-100,101) for v in range(-100,101)]
    best=min(all_rows,key=lambda t:(t[0],t[1],sum(x*x for x in t[2]),t[2]))
    min_pred=min(t[1] for t in all_rows)
    # The documented inverse neighborhoods are clipped to legal commands.
    aa,b,c,d=(params[k] for k in ("xu","xv","yu","yv"))
    det=aa*d-b*c
    local=set()
    for shift in (0,params["shift"]):
        tx=10000*(target[0]-shift)-params["x0"]
        ty=10000*target[1]-params["y0"]
        u0=round((d*tx-b*ty)/det)
        v0=round((aa*ty-c*tx)/det)
        local.update((u,v) for u in range(max(-100,u0-5),min(100,u0+5)+1)
                     for v in range(max(-100,v0-5),min(100,v0+5)+1))
    local_rows=[t for t in all_rows if tuple(t[2]) in local]
    sent=row["targets"][index]["new"]
    result.append(dict(robot=name,index=index,target=target,
        true_min_max_axis_error=best[0],example_command=best[2],true_position=best[3],
        new_prediction=best[4],minimum_predicted_error=min_pred,
        local_min_predicted_error=min(t[1] for t in local_rows),
        local_min_true_error=min(t[0] for t in local_rows),
        true_optimum_in_search=any(t[0]==best[0] for t in local_rows),
        all_true_success_commands=sum(t[0]<=4 for t in all_rows),
        local_true_success_commands=sum(t[0]<=4 for t in local_rows),
        actual_new=sent))
stats=Counter()
machines=defaultdict(set)
for r in group:
    for e in r["targets"]:
        old,new=e["old"],e["new"]
        recovered=old["outcome"]!="success" and new["outcome"]=="success"
        if recovered:
            stats["recovered"]+=1
            machines["recovered"].add(r["robot"])
        if old["outcome"]=="success":
            state=("retained_changed_command" if old["command"]!=new["command"] else
                   "retained_same_command") if new["outcome"]=="success" else "regressed"
            stats[state]+=1
            machines[state].add(r["robot"])
print(json.dumps(dict(cases=result,paired=dict(stats),
    machines={k:sorted(v,key=lambda x:int(x.split(".")[1])) for k,v in machines.items()}),indent=2))
