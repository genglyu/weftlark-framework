"""Independent result audit. No author or benchmark imports."""
import hashlib
import json
from pathlib import Path
import random
import runpy
import sys
from collections import Counter

HERE = Path(__file__).resolve().parent
R = runpy.run_path(str(HERE.parent / "revision/audit.py"))
OLD = R["OLD"]
SHA = "925a8b1a4a0dc9896d7c9d57bb81f78b0c7cf11a2e3c277ef79e0f2b465cdbd9"
require = R["require"]


def position(name, u, v, group):
    p = OLD["machine"](name)
    x,y = OLD["truth"](p,u,v,"regular")
    if group.endswith("shifted") and 22 <= u <= 52 and 22 <= v <= 52:
        x += 12
    if group.endswith("varied"):
        i = int(name.split(".")[1])
        if 8+i%14 <= u <= 38+(7*i)%22 and 9+(5*i)%15 <= v <= 40+(11*i)%20:
            x += 12 if i%2 == 0 else -12
    if group.endswith("remote") and -45 <= u <= -15 and 18 <= v <= 48:
        x += 12
    return [x,y]


def measured(name, cmds, group, phase):
    counts = Counter()
    result = []
    for u,v in cmds:
        n = counts[u,v]
        counts[u,v] += 1
        x,y = position(name,u,v,group)
        seed = hashlib.sha256(repr(("recovery-test-v1", name, phase, u,v,n)).encode()).digest()
        r = random.Random(int.from_bytes(seed,"big"))
        result.append([u,v,x+r.randint(-1,1),y+r.randint(-1,1)])
    return result


def model_predict(p, cmd):
    if p is None or cmd is None:
        return None
    u,v = cmd
    if not (-100 <= u <= 100 and -100 <= v <= 100):
        return None
    x,y = R["predict"](p,cmd)
    if p["mode"] == 0:
        return [x,y]
    if p["lu"] <= u <= p["hu"] and p["lv"] <= v <= p["hv"]:
        return [x+p["dx"],y+p["dy"]]
    if u < p["ou"] or u > p["pu"] or v < p["ov"] or v > p["pv"]:
        return [x,y]
    return None


def public_checks(old):
    names = {"A":"transfer.0", "B":"transfer.1"}
    records = R["read_json"](HERE / "records.json")
    raw = old / "episodes.jsonl"
    frozen = [r for r in R["read_lines"](raw) if r["group"] == "fresh.shifted"][:2]
    expected = [dict(alias=alias,base=r["base"],base_fit=[q[:4] for q in r["base_fit"]],
                     base_witness=[q[:4] for q in r["base_witness"]],
                     extra_fit=[q[:4] for q in r["extra_fit"]],fit=None)
                for alias,r in zip(("A","B"),frozen)]
    require(records == expected, "public records")
    for n in (1,2):
        queries = R["read_json"](HERE / f"queries{n}.json")
        responses = R["read_json"](HERE / f"responses{n}.json")
        require(len(queries) <= 24 and len(queries) == len(responses), "public budget")
        seen = Counter()
        for (alias,u,v), response in zip(queries,responses):
            name = names[alias]
            k = (alias,u,v)
            x,y = OLD["truth"](OLD["machine"](name),u,v,"regular")
            if 22 <= u <= 52 and 22 <= v <= 52:
                x += 12
            seed = hashlib.sha256(repr(("recovery-probe-v1",n,name,u,v,seen[k])).encode()).digest()
            seen[k] += 1
            r = random.Random(int.from_bytes(seed,"big"))
            require(response == [alias,u,v,x+r.randint(-1,1),y+r.randint(-1,1)], "public response")


def check_result(entry, target, name, group, gate=None):
    cmd = entry["command"]
    require(cmd is None or R["check_command"](cmd), "command")
    if cmd is None:
        require(entry["position"] is None and entry["outcome"] in ("reject","unknown"),
                "unsent result")
    else:
        pos = position(name,*cmd,group)
        require(entry["position"] == pos, "true position")
        error = max(abs(a-b) for a,b in zip(pos,target))
        require(entry["outcome"] == ("success" if error <= 4 else "failure"), "score")
    return entry["outcome"]


def prediction_gate(preds, rows):
    return R["gate"](preds, rows)


def old_prediction_gate(preds, rows):
    require(len(preds) == len(rows), "prediction count")
    if not rows or any(p is None for p in preds):
        return "unknown"
    require(all(len(p)==2 and all(type(x) is int for x in p) for p in preds), "prediction")
    return "reject" if any(max(abs(p[i]-r[i+2]) for i in (0,1)) > 4
                           for p,r in zip(preds,rows)) else "accept"


def legal(cmd):
    return cmd is None or R["check_command"](cmd)


def sample(name, cmds, group, replay, phase, prior=()):
    counts = Counter(tuple(r[:2]) for r in prior)
    out = []
    for u,v in cmds:
        n = counts[u,v]
        counts[u,v] += 1
        if replay:
            cond = group.split(".")[1]
            p = OLD["machine"](name)
            x,y = OLD["truth"](p,u,v,"regular")
            if cond == "shifted" and 22 <= u <= 52 and 22 <= v <= 52:
                x += 12
            r = R["rng"]("measurement",name,"extra_fit" if phase=="probe" else "extra_witness",u,v,n)
            out.append([u,v,x+r.randint(-1,1),y+r.randint(-1,1)])
        else:
            out.extend(measured(name,[(u,v)],group,phase) if n == 0 else
                       sample_occurrence(name,u,v,group,phase,n))
    return out


def sample_occurrence(name,u,v,group,phase,n):
    x,y = position(name,u,v,group)
    seed = hashlib.sha256(repr(("recovery-test-v1",name,phase,u,v,n)).encode()).digest()
    r = random.Random(int.from_bytes(seed,"big"))
    return [[u,v,x+r.randint(-1,1),y+r.randint(-1,1)]]


def combine(*checks):
    return "reject" if "reject" in checks else "unknown" if "unknown" in checks else "accept"


def check_decision(e, target, gate, name, group, pred=None, detailed=False):
    cmd = e["command"]
    require(legal(cmd), "illegal command")
    if detailed:
        proposed, p = e["proposed"], e["predicted"]
        require(legal(proposed), "illegal proposal")
        if pred is not None:
            require(p == pred(proposed), "prediction")
        require(p is None or (len(p)==2 and all(type(v) is int for v in p)), "prediction shape")
        if gate != "accept":
            require(proposed is None and p is None, "closed gate")
            reason = gate
        elif proposed is None or p is None:
            reason = "unknown"
        elif max(abs(a-b) for a,b in zip(p,target)) > 4:
            reason = "prediction_error"
        else:
            reason = None
        require(e["reason"] == reason and cmd == (proposed if reason is None else None), "send")
        if "error" in e:
            pos = position(name,*cmd,group) if cmd is not None else None
            require(e["error"] == (max(abs(a-b) for a,b in zip(pos,target)) if pos else None), "error")
    else:
        require(gate == "accept" or cmd is None, "closed gate")
    return check_result(e,target,name,group)


def audit(new, old):
    public_checks(old)
    require((new / "candidate-sha256.txt").read_text().strip() ==
            "d088cd2fb520ccde1370d1d0b7f8aa0fd0d43886ddef9e57b2a2f2e8e801593b",
            "result candidate digest")
    diagnostics = {}
    split = {"public_2":{}, "unseen_34":{}}
    raw = (old / "episodes.jsonl").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SHA, "old digest")
    frozen = {(r["group"],r["robot"]):r for r in map(json.loads,raw.splitlines())}
    rows = R["read_lines"](new / "episodes.jsonl")
    groups = ("replay.shifted","replay.clean","new.clean","new.shifted","new.varied","new.remote")
    require(len(rows) == 168, "episode count")
    summary = {}
    offset = 0
    for group in groups:
        replay = group.startswith("replay.")
        n = 36 if replay else 24
        stats = {k:Counter() for k in ("v1","v2","v3","paired")}
        detail = diagnostics[group] = dict(public_machines=0, unseen_machines=0,
                                           regressed_machines_v1=0, regressed_machines_v2=0,
                                           probes_in_changed_region=0, witnesses_in_changed_region=0)
        for i in range(n):
            row = rows[offset]; offset += 1
            name = f"transfer.{i}" if replay else f"recovery.{i}"
            require((row["group"],row["robot"]) == (group,name), "identity")
            original = frozen[("fresh."+group.split(".")[1],name)] if replay else None
            base, bf, bw = row["base"], row["base_fit"], row["base_witness"]
            if replay:
                require((base,bf,bw,row["prior"],row["prior_gate"]) ==
                        (original["base"],[r[:4] for r in original["base_fit"]],
                         [r[:4] for r in original["base_witness"]],
                         original["extra_fit"],original["new_gate"]), "replay origin")
                require((row["prior_params"],row["prior_witness"],row["prior_wp"],row["prior_op"]) ==
                        (original["params"],original["new_witness"],original["witness_predictions"],
                         original["old_witness_predictions"]), "prior origin")
                oldgate = original["old_gate"]
                targets = [t["target"] for t in original["targets"]]
            else:
                probes = R["PROBES"]
                wit = R["WITNESSES"]
                require(bf == sample(name,probes,group,False,"probe")
                        and bw == sample(name,wit,group,False,"witness"), "base measurements")
                oldgate = R["old_gate"](base,bw)
                r = OLD["rng"]("targets",name)
                targets = [[r.randint(-55,55),r.randint(-55,55)] for _ in range(32)]
            detail["public_machines" if name in ("transfer.0","transfer.1") else "unseen_machines"] += 1
            def affected(q):
                u,v = q[:2]
                if group.endswith("shifted"):
                    return 22 <= u <= 52 and 22 <= v <= 52
                if group.endswith("varied"):
                    return 8+i%14 <= u <= 38+(7*i)%22 and 9+(5*i)%15 <= v <= 40+(11*i)%20
                return group.endswith("remote") and -45 <= u <= -15 and 18 <= v <= 48
            detail["probes_in_changed_region"] += sum(map(affected,bf+row["prior"]+row["rows"]))
            detail["witnesses_in_changed_region"] += sum(map(affected,bw+row["prior_witness"]+row["witness"]))
            require(row["old_gate"] == oldgate, "old gate")
            if base is not None:
                require(set(base) == set(R["KEYS"]) | {"bad"}, "base fields")
                bad = any(abs(R["predict"](base,q[:2])[j]-q[j+2]) > 4
                          for q in bf for j in (0,1))
                require(base["bad"] == int(bad), "base residual flag")
            fitted = row["params"]
            if fitted is None:
                detail["no_fit"] = detail.get("no_fit",0)+1
            elif fitted["mode"] == 0:
                detail["affine_only"] = detail.get("affine_only",0)+1
            else:
                detail["rectangle"] = detail.get("rectangle",0)+1
                if group.endswith("shifted"):
                    bounds, dx = (22,52,22,52),12
                elif group.endswith("varied"):
                    bounds, dx = (8+i%14,38+7*i%22,9+5*i%15,40+11*i%20),12 if i%2==0 else -12
                elif group.endswith("remote"):
                    bounds, dx = (-45,-15,18,48),12
                else:
                    bounds, dx = None,0
                q = tuple(fitted[k] for k in ("lu","hu","lv","hv"))
                if bounds is not None:
                    detail["exact_region"] = detail.get("exact_region",0)+(q==bounds)
                    detail["inner_region"] = detail.get("inner_region",0)+(q[0]>=bounds[0] and q[1]<=bounds[1]
                        and q[2]>=bounds[2] and q[3]<=bounds[3])
                    detail["exact_shift"] = detail.get("exact_shift",0)+((fitted["dx"],fitted["dy"])==(dx,0))
            if fitted is not None:
                require(base is not None and all(fitted[k] == base[k] for k in R["KEYS"])
                        and fitted["bad"] == 0 and fitted["mode"] in (0,1),
                        "fitted base coefficients")
            prior, extra = row["prior"], row["rows"]
            require(len(prior) <= 20 and len(extra) <= 20, "budget")
            if not replay:
                require(prior == sample(name,[r[:2] for r in prior],group,False,"probe",bf),
                        "prior readings")
            require(extra == sample(name,[r[:2] for r in extra],group,replay,"probe",
                                    () if replay else bf), "new readings")
            w = row["witness"]
            require(len(w) == (2 if row["params"] is not None else 0), "witness count")
            cmds = [tuple(r[:2]) for r in w]
            require(len(set(cmds)) == len(cmds) and not set(cmds).intersection(
                tuple(r[:2]) for r in bf+bw+extra), "witness reuse")
            require(w == sample(name,[list(q) for q in cmds],group,replay,"witness",
                                () if replay else bw), "witness readings")
            gate = combine(prediction_gate(row["wp"],w),prediction_gate(row["op"],bw))
            require(row["gate"] == gate, "gate")
            if group == "new.remote":
                checks = detail.setdefault("gate_explanations", {})
                # Group by the missing old-witness command, not by numeric predictions.
                reason = json.dumps(dict(gate=gate, new_witness=prediction_gate(row["wp"],w),
                    missing_old=[q[:2] for q,p in zip(bw,row["op"]) if p is None]),
                    sort_keys=True, separators=(",",":"))
                checks[reason] = checks.get(reason,0) + 1
            pp = row["prior_params"]
            pw = row["prior_witness"]
            require(len(pw) == (2 if pp is not None else 0), "V2 witness count")
            if not replay:
                require(pw == sample(name,[r[:2] for r in pw],group,False,"witness",bw),
                        "V2 witness readings")
            if pp is not None:
                require(row["prior_wp"] == [R["revised_predict"](pp,r[:2]) for r in row["prior_witness"]]
                        and row["prior_op"] == [R["revised_predict"](pp,r[:2]) for r in bw], "V2 predictions")
            pg = combine(prediction_gate(row["prior_wp"],row["prior_witness"]),
                         prediction_gate(row["prior_op"],bw))
            require(pg == row["prior_gate"], "V2 gate")
            require([t["target"] for t in row["targets"]] == targets and len(targets)==32, "targets")
            states = []
            predictions = {}
            def remember(command, prediction):
                if command is not None:
                    key = tuple(command)
                    require(key not in predictions or predictions[key] == prediction,
                            "inconsistent V3 prediction")
                    predictions[key] = prediction
            require(len(row["wp"]) == len(w) and len(row["op"]) == len(bw), "V3 predictions")
            for r,p in zip(w+bw,row["wp"]+row["op"]):
                require(p == model_predict(row["params"],r[:2]), "V3 witness prediction")
                remember(r[:2],p)
            for j,t in enumerate(row["targets"]):
                if replay:
                    require(t["v1"] == original["targets"][j]["old"]
                            and t["v2"] == original["targets"][j]["new"], "prior outcomes")
                v1 = check_decision(t["v1"],t["target"],oldgate,name,group,
                                    lambda q:R["predict"](base,q),not replay)
                v2 = check_decision(t["v2"],t["target"],pg,name,group,
                                    lambda q:R["revised_predict"](pp,q),not replay)
                v3 = check_decision(t["v3"],t["target"],gate,name,group,detailed=True)
                require(t["v3"]["predicted"] == model_predict(row["params"],t["v3"]["proposed"]),
                        "V3 model prediction")
                remember(t["v3"]["proposed"],t["v3"]["predicted"])
                states.append((v1,v2,v3))
                local = t["local"]
                require(all(legal(local[k]) for k in ("stop","cut","spent")), "local command")
            for k,method in enumerate(("v1","v2","v3")):
                c=stats[method]; c["machines"]+=1; c["targets"]+=32
                for state in ("success","failure","reject","unknown"):
                    count=sum(s[k]==state for s in states)
                    c[state]+=count; c["machines_with_"+state]+=bool(count)
                c["issued"]+=sum(t[method]["command"] is not None for t in row["targets"])
            if group == "replay.shifted":
                sub = split["public_2" if i<2 else "unseen_34"]
                for k,method in enumerate(("v1","v2","v3")):
                    c = sub.setdefault(method, Counter())
                    for state in ("success","failure","reject","unknown"):
                        c[state] += sum(t[k] == state for t in states)
                    c["unissued"] += sum(t[method]["command"] is None for t in row["targets"])
                    if k<2:
                        c["v3_recovered"] += sum(t[k]!="success" and t[2]=="success" for t in states)
                        c["v3_regressed"] += sum(t[k]=="success" and t[2]!="success" for t in states)
            for k,method in enumerate(("v1","v2")):
                detail["regressed_machines_"+method] += any(s[k]=="success" and s[2]!="success" for s in states)
                for s in states:
                    stats["paired"][method+"_recovered"]+=s[k]!="success" and s[2]=="success"
                    stats["paired"][method+"_regressed"]+=s[k]=="success" and s[2]!="success"
            for method,probes,wits in (("v2",prior,row["prior_witness"]),("v3",extra,w)):
                stats[method]["extra_probe_reads"]+=len(probes)
                stats[method]["extra_witness_reads"]+=len(wits)
        summary[group] = {k:dict(v) for k,v in stats.items()}
    require(summary == R["read_json"](new / "summary.json"), "summary")
    return dict(summary=summary, diagnostics=diagnostics, shifted_split=split)


if __name__ == "__main__":
    if len(sys.argv)!=3:
        sys.exit("usage: audit.py NEW_RESULT_DIRECTORY OLD_RESULT_DIRECTORY")
    try:
        require(hashlib.sha256((HERE.parents[2] / "examples/transfer_lab/recovered.py").read_bytes()).hexdigest()
                == "d088cd2fb520ccde1370d1d0b7f8aa0fd0d43886ddef9e57b2a2f2e8e801593b", "author digest")
        print(json.dumps(audit(Path(sys.argv[1]),Path(sys.argv[2])),indent=2))
    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
        sys.exit(f"audit failed: {exc}")
