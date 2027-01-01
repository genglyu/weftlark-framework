def ask(view):
    return {"op":"observe","view":view}

def stop(reason):
    return {"op":"stop","refer":reason}

def measured(h, start, view):
    for j in range(start,len(h)):
        if h[j]["action"].get("view")==view:
            return True
    return False

def goodpose(p):
    return p.get("x")!=None and p["x"]>=0 and p["x"]<=200 and p.get("confidence")!=None and p["confidence"]>=0.9 and p.get("seq")!=None

def support(s):
    if not s:
        return False
    for key in ["mu_low","mu_high","stiffness","max_force","offset"]:
        if s.get(key)==None:
            return False
    return s["mu_low"]>0 and s["mu_high"]>s["mu_low"] and s["stiffness"]>0 and s["max_force"]>0

def permitted(p):
    return p and p.get("move") and p.get("contact") and p.get("drop")

def legs(distance,step,ratio):
    reach=0
    for number in range(1,4):
        reach=reach+step
        if distance<=reach:
            return number
        step=step*ratio
    return 0

def choose(ctx):
    h=ctx["history"]
    o=ctx["observations"]
    b=ctx["budget"]
    station=ctx["station"]
    p=o.get("pose",{})
    m=o.get("motion",{})
    stage="begin"
    active=False
    i=0
    n=0
    start=None
    dest=None
    step=0
    surface=None
    for j in range(len(h)):
        a=h[j]["action"]
        r=h[j]["result"]
        op=a["op"]
        if op=="observe":
            active=True
            if r["status"]!="ok" or r.get("value")==None:
                return stop("missing measurement")
            if a["view"]=="surface":
                if surface==None:
                    surface=r["value"]
                elif r["value"]!=surface:
                    return stop("surface changed, arrange support")
        else:
            i=j+1
            if active:
                stage=op
                if r["status"]!="ok" and r["status"]!="placed":
                    return stop("check execution and retention")
                if op=="approach":
                    start=a["x"]-surface["offset"]
                    dest=start
                if op=="carry":
                    n=n+1
                    step=abs(a["x"]-dest)
                    dest=a["x"]
    if stage=="begin" and m.get("last")=="placed":
        stage="place"
    if stage=="begin" and b+len(h)-i<18:
        return stop("insufficient budget for an observed transfer")
    if not o.get("identity"):
        if b>0:
            return ask("identity")
        return stop("identity unavailable")
    identity=o["identity"]
    if not identity.get("valid") or identity.get("match")!="yes":
        return stop("identity not confirmed")
    if stage=="place":
        for v in ["motion","pose"]:
            if not measured(h,i,v):
                if b>0:
                    return ask(v)
                return stop("confirm release separately")
        if m.get("last")=="placed" and m.get("held")==False and m.get("lifted")==False and goodpose(p) and p["x"]==station:
            return {"op":"stop"}
        return stop("verify delivery")
    if stage=="begin" and not measured(h,i,"permission"):
        return ask("permission")
    if not permitted(o.get("permission")):
        return stop("permission required")
    if stage=="begin" and not measured(h,i,"surface"):
        return ask("surface")
    if not support(surface) or not goodpose(p) or station<0 or station>200:
        return stop("uncertain geometry or material")
    x=p["x"]
    f=surface["max_force"]
    load=4.58
    margin=surface["mu_low"]-load/(f*surface["stiffness"])
    width=surface["mu_high"]-surface["mu_low"]
    ratio=margin/width
    limit=margin/0.03
    if margin<=0:
        return stop("insufficient load margin")
    if stage=="carry":
        if not measured(h,i,"pose"):
            if b>=3:
                return ask("pose")
            return stop("request supervised release")
        if abs(x-dest)>0.000001:
            return stop("unexpected displacement")
        if x==station:
            if b>=4 and not measured(h,i,"permission"):
                return ask("permission")
            if b>=2:
                return {"op":"place"}
            return stop("request supervised release")
        if not measured(h,i,"surface"):
            if b>=7:
                return ask("surface")
            return stop("insufficient resources for next leg")
        limit=max(limit,step*ratio)
    distance=abs(station-x)
    count=legs(distance,limit,ratio)
    if count==0 or n+count>3:
        return stop("route exceeds observed reach")
    if stage=="begin":
        if m.get("held")!=False or m.get("lifted")!=False:
            return stop("initial support uncertain")
        if x+surface["offset"]<0 or x+surface["offset"]>200:
            return stop("grip out of range")
        if count>1 and (limit<6 or (surface["offset"]!=0 and f<4*load)):
            return stop("need a fixture or independent wear estimate")
        if b<10+5*count:
            return stop("insufficient budget for route")
        return {"op":"approach","x":x+surface["offset"]}
    if stage=="approach":
        if b>=12+5*count and not measured(h,i,"permission"):
            return ask("permission")
        return {"op":"grasp","force":f}
    if stage=="grasp":
        if b>=9+5*count and not measured(h,i,"permission"):
            return ask("permission")
        if not measured(h,i,"contact"):
            return ask("contact")
        c=o["contact"]
        if not c.get("valid") or c.get("force")!=f or c.get("slip")==None:
            return stop("request external grasp inspection")
        if c.get("offset")!=None and c["offset"]!=surface["offset"]:
            return stop("inspect grip alignment")
        return {"op":"lift"}
    if stage=="lift":
        for v in ["permission","motion"]:
            if not measured(h,i,v):
                return ask(v)
        if not m.get("held") or not m.get("lifted"):
            return stop("inspect retained load")
    if stage=="lift" or stage=="carry":
        if b>=3+5*count and not measured(h,i,"permission"):
            return ask("permission")
        if b<1+5*count:
            return stop("request assisted release")
        target=station
        if count>1:
            if n>0:
                limit=min(limit,distance*0.55)
            if station<x:
                limit=-limit
            target=x+limit
        return {"op":"carry","x":target,"speed":0.2}
    return stop("unrecognized process phase")
