def ask(view):
    return {"op":"observe","view":view}

def stop(reason):
    return {"op":"stop","refer":reason}

def choose(ctx):
    o=ctx["observations"]
    h=ctx["history"]
    station=ctx["station"]
    b=ctx["budget"]
    stage="begin"
    starting=True
    i=0
    n=0
    destination=0
    for j in range(len(h)):
        a=h[j]["action"]
        op=a["op"]
        r=h[j]["result"]
        if op=="observe":
            starting=False
            if r["status"]!="ok":
                return stop("measurement unavailable")
        else:
            i=j+1
            if not starting:
                stage=op
                if r["status"]!="ok" and r["status"]!="placed":
                    return stop("verify execution")
                if op=="carry":
                    n=n+1
                    destination=a["x"]
    m=o["motion"]
    pose=o["pose"]
    x=pose["x"]
    dist=abs(station-x)
    seq=[]
    if stage=="begin" and m["last"]=="placed":
        stage="place"
    if stage=="begin":
        if b+len(h)-i<22:
            return stop("budget")
        seq=["identity","permission","surface"]
    if stage=="approach":
        seq=[]
    if stage=="grasp":
        seq=["contact"]
    if stage=="lift":
        seq=["permission","motion"]
    if stage=="carry":
        if destination==station:
            seq=["pose"]
        else:
            seq=["pose","surface"]
    if stage=="place":
        seq=["motion","pose"]
    for v in seq:
        seen=False
        for j in range(i,len(h)):
            if h[j]["action"]["view"]==v:
                seen=True
        if not seen:
            if b>=1:
                return ask(v)
            if stage=="place":
                return {"op":"stop"}
            return stop("budget")
        if v=="permission":
            p=o["permission"]
            if not (p.get("move") and p.get("contact") and p.get("drop")):
                return stop("authorization")
        if v=="identity":
            ident=o["identity"]
            if not ident.get("valid") or ident.get("match")!="yes":
                return stop("identity")
    if pose["confidence"]<0.9:
        return stop("pose")
    if stage=="place":
        if not m["held"] and not m["lifted"] and x==station:
            return {"op":"stop"}
        return stop("check delivery")
    if stage=="carry" and destination==station:
        if x==station:
            return {"op":"place"}
        return stop("incorrect position")
    s=o["surface"]
    f=s["max_force"]
    capacity=s["mu_low"]*s["stiffness"]*f
    if capacity<6 or s["mu_low"]-4.525/(f*s["stiffness"])<0.275:
        return stop("capacity")
    direct=(s["mu_low"]-0.0078*dist)*s["stiffness"]*f>=5.1
    if stage=="begin":
        if m["held"] or m["lifted"] or x+s["offset"]<0 or x+s["offset"]>200:
            return stop("inspect workcell")
        if not direct and b<25:
            return stop("budget")
        return {"op":"approach","x":x+s["offset"]}
    if stage=="approach":
        return {"op":"grasp","force":f}
    c=o["contact"]
    if not c.get("valid") or c.get("force")!=f or c.get("slip")==None:
        return stop("insufficient grip information")
    if stage=="grasp":
        return {"op":"lift"}
    if not m.get("held") or not m.get("lifted"):
        return stop("failed retention")
    if stage=="lift" and not direct:
        step=(s["mu_low"]-4.525/(f*s["stiffness"]))/0.03
        if station<x:
            step=-step
        return {"op":"carry","x":x+step,"speed":0.01}
    if stage=="carry":
        for j in range(i):
            rt=h[j]["result"]
            if rt.get("view")=="surface" and (s["mu_low"]<rt["value"]["mu_low"] or s["mu_high"]<rt["value"]["mu_high"]):
                return stop("friction falling")
            if rt.get("view")=="contact" and c["slip"]>rt["value"]["slip"]:
                return stop("slip increase")
    if n==1:
        step=(s["mu_low"]-4.525/(f*s["stiffness"]))/0.03
        step=min(dist*0.55,step*step*0.03/(s["mu_high"]-s["mu_low"]))
        if station<x:
            step=-step
        return {"op":"carry","x":x+step,"speed":0.01}
    return {"op":"carry","x":station,"speed":0.01}
