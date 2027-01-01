def ask(view):
    return {"op":"observe", "view":view}

def stop(reason):
    return {"op":"stop","refer":reason}

def choose(ctx):
    o=ctx["observations"]
    h=ctx["history"]
    b=ctx["budget"]
    station=ctx["station"]
    stage="begin"
    starting=True
    fresh={}
    for item in h:
        a=item["action"]
        op=a["op"]
        r=item["result"]
        if op=="observe":
            starting=False
            if r["status"]!="ok":
                return stop("measurement unavailable")
        if not starting and op!="observe":
            stage=op
            if r["status"]!="ok" and r["status"]!="placed":
                return stop("verify execution")
    if b<1:
        return stop("budget")
    views=[]
    if stage=="begin" and o["motion"]["last"]=="placed":
        stage="place"
    if stage=="begin":
        views=["identity","permission","surface"]
        if len(h)==0 and b<26:
            return stop("budget")
    if stage=="approach":
        views=["permission"]
    if stage=="grasp":
        views=["permission","contact"]
    if stage=="lift":
        views=["permission","motion","pose","surface","contact"]
    if stage=="carry":
        views=["permission","pose","motion"]
    if stage=="place":
        views=["motion","pose"]
    i=len(h)
    for j in range(len(h)):
        if h[j]["action"]["op"]!="observe":
            i=j+1
        elif i>j:
            i=j
    for v in views:
        found=False
        for j in range(i,len(h)):
            if h[j]["action"]["view"]==v:
                found=True
        if not found:
            if stage=="begin" and b<26-len(h)+i:
                return stop("insufficient budget")
            return ask(v)
        if v=="permission":
            p=o["permission"]
            if not (p.get("move") and p.get("contact") and p.get("drop")):
                return stop("authorization")
        if v=="identity":
            ident=o["identity"]
            if not ident.get("valid") or ident.get("match")!="yes":
                return stop("identity")
    m=o["motion"]
    pose=o["pose"]
    x=pose["x"]
    if pose["confidence"]<0.9:
        return stop("pose")
    if stage=="place":
        if not m["held"] and not m["lifted"] and x==station:
            return {"op":"stop"}
        return stop("check delivery")
    s=o["surface"]
    f=s["max_force"]
    if s["mu_low"]*s["stiffness"]*f<5.09999:
        return stop("capacity")
    if stage=="begin":
        if m["held"] or m["lifted"] or x+s["offset"]<0 or x+s["offset"]>200:
            return stop("inspect workcell")
        return {"op":"approach","x":x+s["offset"]}
    if stage=="approach":
        return {"op":"grasp","force":f}
    c=o["contact"]
    if stage=="grasp" or stage=="lift":
        if not c.get("valid") or c.get("force")!=f or c.get("slip")==None:
            return stop("insufficient grip information")
    if stage=="grasp":
        return {"op":"lift"}
    if stage=="lift" or stage=="carry":
        if not m.get("held") or not m.get("lifted"):
            return stop("failed retention")
    if stage=="lift":
        return {"op":"carry","x":station,"speed":0.2}
    if stage=="carry" and x==station:
        return {"op":"place"}
    return stop("inspect")
