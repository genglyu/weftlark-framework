"""Post-score fallback cross-check. No candidate or coverage module execution."""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import runpy
import sys

A=runpy.run_path(str(Path(__file__).resolve().with_name("audit.py")))
require=A["require"]


def response(m,q):
    a,b,c=m
    return round_fraction(a*q[0]+b*q[1]+100*c)


def round_fraction(n):
    q,r=divmod(n,100)
    return q+(r>50 or (r==50 and q%2!=0))


@lru_cache(None)
def models(cal, rows):
    result=[]
    for axis in (2,3):
        candidates=[]
        for c in range(cal[0][axis]-1,cal[0][axis]+2):
            def slopes(delta):
                return range(-((150-100*delta)//90),(100*delta+150)//90+1)
            for a in slopes(cal[1][axis]-c):
                for b in slopes(cal[3][axis]-c):
                    m=(a,b,c)
                    if all(abs(response(m,r)-r[axis])<=1 for r in cal):
                        candidates.append(m)
        if axis==3:
            result.append(tuple(m for m in candidates if all(abs(response(m,r)-r[3])<=1 for r in rows)))
            continue
        explanations=[]
        for m in candidates:
            inside=[];outside=[];shifts=[]
            for r in rows:
                d=r[2]-response(m,r)
                if abs(d)<=1: outside.append(r[:2])
                else: inside.append(r[:2]);shifts.append(d)
            if shifts:
                lo,hi=max(shifts)-1,min(shifts)+1
                if lo>hi or (lo>-3 and hi<3): continue
            def encloses(points,other):
                if not points:return False
                u,v=zip(*points)
                return any(min(u)<=x<=max(u) and min(v)<=y<=max(v) for x,y in other)
            if not encloses(inside,outside):
                explanations.append((m,tuple(inside),tuple(outside)))
        result.append(tuple(explanations))
    return tuple(result)


def supported(cal,rows,q,target):
    x,y=models(tuple(map(tuple,cal)),tuple(map(tuple,rows)))
    if not x or not y or q is None or not A["legal"](q) or not A["legal"](target) or max(map(abs,target))>55:
        return False
    for m,inside,outside in x:
        pts=(*inside,tuple(q))
        us,vs=zip(*pts)
        if not any(min(us)<=u<=max(us) and min(vs)<=v<=max(vs) for u,v in outside):
            return False
        if abs(response(m,q)-target[0])>4:return False
    return all(abs(response(m,q)-target[1])<=4 for m in y)


def main(directory, expected_path):
    raw=(directory/"episodes.jsonl").read_bytes()
    report={}
    missing={}
    def contradiction(preds, readings):
        return len(preds) != len(readings) or any(
            p is not None and any(p[i] is not None and r[i+2] is not None
                                  and abs(p[i]-r[i+2])>4 for i in (0,1))
            for p,r in zip(preds,readings))
    for line in raw.splitlines():
        row=json.loads(line); group,name=row["group"],row["robot"]
        require(name not in report.get(group, {}), "duplicate machine")
        missing.setdefault(group, [])
        if row["params"] is None:
            missing[group].append(name)
        c=Counter(); cal=row["base_fit"]; reads=row["rows"]
        for t in row["targets"]:
            c["targets"]+=1
            old=t["v1"]["outcome"]=="success";before=t["v3"]["outcome"]=="success"
            q=None
            if t["v3"]["command"] is not None or t["v3"]["outcome"]!="unknown":
                reason="ineligible"
            elif (row["gate"] not in ("accept","unknown")
                  or contradiction(row["wp"],row["witness"])
                  or contradiction(row["op"],row["base_witness"])):
                reason="contradiction"
            else:
                reason="unsupported"
                for label,cmd in (("v1",t["v1"]["command"]),("local",t["local"]["spent"])):
                    if supported(cal,reads,cmd,t["target"]) and supported(cal,reads+row["witness"],cmd,t["target"]):
                        q=cmd;reason=label;break
            c["fallback_"+reason]+=1
            success=before
            if q is not None:
                pos=A["position"](name,*q,group)
                success=max(abs(a-b) for a,b in zip(pos,t["target"]))<=4
                u,v=q
                i=int(name.split(".")[-1])
                affected=(group.endswith("shifted") and 22<=u<=52 and 22<=v<=52 or
                    group.endswith("changed") and 15<=u<=45 and 15<=v<=45 or
                    group.endswith("negative") and 15<=u<=45 and 15<=v<=45 or
                    group.endswith("varied") and 8+i%14<=u<=38+7*i%22 and 9+5*i%15<=v<=40+11*i%20 or
                    group.endswith("remote") and -45<=u<=-15 and 18<=v<=48)
                c["fallback_affected"]+=affected
                c["fallback_failed"]+=not success
                c["fallback_success"]+=success
            c["success"]+=success;c["v1_success"]+=old;c["v3_success"]+=before
            c["recovered_v3"]+=success and not before
            c["regressed_v1"]+=old and not success
            c["unserved"]+=not success and q is None and t["v3"]["command"] is None
        report.setdefault(group,{})[name]=dict(c)
    expected=json.loads(expected_path.read_text())
    require(hashlib.sha256(raw).hexdigest()==expected["input_sha256"],"input digest")
    sizes={"replay.shifted":36,"replay.clean":36,"new.clean":24,
           "new.shifted":24,"new.varied":24,"new.remote":24}
    require(set(report)==set(sizes)==set(expected["machines"])==set(expected["totals"]),
            "group set")
    require(missing == expected["no_complete_parameters"], "missing parameters")
    keys=("targets","fallback_v1","fallback_local","fallback_ineligible",
          "fallback_contradiction","fallback_unsupported","fallback_affected","fallback_failed",
          "fallback_success","success","v1_success","v3_success","recovered_v3","regressed_v1","unserved")
    for g,robots in report.items():
        prefix="transfer" if g.startswith("replay.") else "recovery"
        names={f"{prefix}.{i}" for i in range(sizes[g])}
        require(set(robots)==names==set(expected["machines"][g]), "machine set")
        for n,c in robots.items():
            require(all(c.get(k,0)==expected["machines"][g][n].get(k,0) for k in keys),
                    "machine counts")
        require({k:sum(c.get(k,0) for c in robots.values()) for k in keys}==expected["totals"][g],
                "group totals")
    return dict(groups=len(report), machines=sum(map(len,report.values())),
                targets=sum(c["targets"] for rs in report.values() for c in rs.values()),
                input_sha256=expected["input_sha256"], matched=True)


if __name__=="__main__":
    if len(sys.argv)!=3:sys.exit("usage: fallback_audit.py RESULT_DIRECTORY EXPECTED_JSON")
    try: print(json.dumps(main(Path(sys.argv[1]),Path(sys.argv[2])),indent=2))
    except (ValueError,KeyError,TypeError,OSError) as e:sys.exit(str(e))
