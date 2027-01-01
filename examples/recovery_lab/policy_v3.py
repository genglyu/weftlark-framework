def seen(view, index, history):
    if index < 0:
        return True
    found = False
    for i in range(index + 1, len(history)):
        a = history[i].get("action", {})
        r = history[i].get("result", {})
        if a.get("op") == "observe" and a.get("view") == view:
            found = r.get("status") == "ok" and r.get("value") != None
    return found


def ask(view, index, h, b, reserve):
    if b < reserve + 1:
        return {"op": "stop"}
    for i in range(index + 1, len(h)):
        a = h[i].get("action", {})
        if a.get("op") == "observe" and a.get("view") == view:
            return {"op": "stop"}
    return {"op": "observe", "view": view}


def choose(ctx):
    stop = {"op": "stop"}
    h = ctx.get("history", [])
    o = ctx.get("observations", {})
    b = ctx.get("budget", 0)
    station = ctx.get("station")
    index = -1
    op = "initial"
    status = None
    drops = 0
    failures = 0
    for i in range(len(h)):
        a = h[i].get("action", {})
        r = h[i].get("result", {})
        p = a.get("op")
        if p == "stop":
            return stop
        if p != "observe":
            index = i
            op = p
            status = r.get("status")
            if status == "dropped":
                drops = drops + 1
            if status != "ok" and not (p == "place" and status == "placed"):
                failures = failures + 1
    if station == None:
        return stop
    if op == "place" and (status == "ok" or status == "placed"):
        if not seen("motion", index, h):
            return ask("motion", index, h, b, 1)
        if not seen("pose", index, h):
            return ask("pose", index, h, b, 0)
        return stop
    identity = o.get("identity")
    if identity == None:
        return ask("identity", -1, h, b, 18)
    if identity.get("valid") != True or identity.get("match") != "yes":
        return stop
    permission = o.get("permission")
    if permission == None:
        return ask("permission", -1, h, b, 18)
    if permission.get("move") != True or permission.get("contact") != True or permission.get("drop") != True:
        return stop
    if op != "initial" and status != "ok":
        if failures > 1 or drops > 1:
            return stop
        if status != "slipped" and status != "dropped" and status != "weak" and status != "miss" and status != "no_contact" and status != "no_lift":
            return stop
        if not seen("motion", index, h):
            return ask("motion", index, h, b, 18)
        m = o.get("motion")
        if m == None or m.get("held") != False or m.get("lifted") != False:
            return stop
        op = "recover"

    if op == "initial" or op == "recover":
        m = o.get("motion")
        if m == None:
            return ask("motion", index, h, b, 18)
        if m.get("last") == "placed" and m.get("held") == False and m.get("lifted") == False:
            return stop
        if m.get("held") != False or m.get("lifted") != False:
            return stop
        if not seen("pose", index, h) or o.get("pose") == None:
            return ask("pose", index, h, b, 18)
        if o.get("surface") == None:
            return ask("surface", -1, h, b, 18)
        pose = o.get("pose")
        s = o.get("surface")
        x = pose.get("x")
        conf = pose.get("confidence")
        offset = s.get("offset")
        limit = s.get("max_force")
        mu = s.get("mu_low")
        stiffness = s.get("stiffness")
        if x == None or conf == None or offset == None or limit == None or mu == None or stiffness == None:
            return stop
        if conf < 0.8 or limit <= 0 or mu <= 0 or stiffness <= 0 or b < 18:
            return stop
        return {"op": "approach", "x": x + offset}

    if op == "approach":
        s = o.get("surface")
        if s == None or b < 16:
            return stop
        limit = s.get("max_force")
        mu = s.get("mu_low")
        stiffness = s.get("stiffness")
        if limit == None or mu == None or stiffness == None or limit <= 0 or mu <= 0 or stiffness <= 0:
            return stop
        force = limit * 0.85
        if mu < 0.3:
            force = limit
        elif stiffness < 0.9:
            force = limit * 0.95
        return {"op": "grasp", "force": force}

    if op == "grasp":
        if not seen("contact", index, h):
            return ask("contact", index, h, b, 13)
        c = o.get("contact")
        if c == None or c.get("valid") != True or c.get("force") == None or c.get("force") <= 0:
            return stop
        if not seen("motion", index, h):
            return ask("motion", index, h, b, 12)
        m = o.get("motion")
        if m == None or m.get("held") != True or m.get("last") == "slipped" or m.get("last") == "dropped" or b < 12:
            return stop
        return {"op": "lift"}

    if op == "lift":
        if not seen("motion", index, h):
            return ask("motion", index, h, b, 9)
        m = o.get("motion")
        if m == None or m.get("held") != True or m.get("lifted") != True or m.get("last") == "slipped" or m.get("last") == "dropped" or b < 9:
            return stop
        s = o.get("surface")
        if s == None:
            return stop
        mu = s.get("mu_low")
        if mu == None:
            return stop
        speed = 10
        if mu < 0.3:
            speed = 5
        return {"op": "carry", "x": station, "speed": speed}

    if op == "carry":
        if not seen("motion", index, h):
            return ask("motion", index, h, b, 5)
        m = o.get("motion")
        if m == None or m.get("held") != True or m.get("lifted") != True or m.get("last") == "slipped" or m.get("last") == "dropped":
            return stop
        if not seen("pose", index, h):
            return ask("pose", index, h, b, 4)
        p = o.get("pose")
        if p == None or p.get("x") == None or p.get("confidence") == None or p.get("confidence") < 0.8:
            return stop
        if abs(p.get("x") - station) > 2 or b < 4:
            return stop
        return {"op": "place"}
    return stop
