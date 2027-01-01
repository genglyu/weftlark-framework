def observed(view, index, history):
    if index == -1:
        return True
    found = False
    for i in range(index + 1, len(history)):
        a = history[i].get("action", {})
        r = history[i].get("result", {})
        if a.get("op") == "observe" and a.get("view") == view:
            found = r.get("status") == "ok" and r.get("value") != None
    return found


def ask(view, index, history, budget, reserve):
    for i in range(index + 1, len(history)):
        a = history[i].get("action", {})
        if a.get("op") == "observe" and a.get("view") == view:
            return {"op": "stop"}
    if budget < reserve + 1:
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
    failures = 0
    previous_force = 0
    for i in range(len(h)):
        a = h[i].get("action", {})
        r = h[i].get("result", {})
        p = a.get("op")
        if p == "stop":
            return stop
        if p != "observe":
            # The initial failed grasp may be a pre-deployment summary.
            if i == 0 and p == "grasp" and (r.get("status") == "no_lift" or r.get("status") == "slipped"):
                index = -1
            else:
                index = i
                op = p
                status = r.get("status")
                if status != "ok" and not (p == "place" and status == "placed"):
                    failures = failures + 1
                    if p == "grasp":
                        previous_force = a.get("force", 0)

    if station == None:
        return stop
    if op == "place" and (status == "ok" or status == "placed"):
        if not observed("motion", index, h):
            return ask("motion", index, h, b, 1)
        if not observed("pose", index, h):
            return ask("pose", index, h, b, 0)
        return stop
    if index == -1:
        m = o.get("motion")
        if m != None and m.get("last") == "placed" and m.get("held") == False and m.get("lifted") == False:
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

    retry = False
    if op != "initial" and status != "ok":
        if op != "grasp" and op != "approach":
            return stop
        if status != "miss" and status != "weak" and status != "slipped" and status != "no_contact":
            return stop
        if failures > 1:
            return stop
        if not observed("motion", index, h):
            return ask("motion", index, h, b, 18)
        m = o.get("motion")
        if m == None or m.get("held") != False or m.get("lifted") != False:
            return stop
        retry = True
        op = "initial"

    if op == "initial":
        m = o.get("motion")
        if index != -1 and not observed("motion", index, h):
            return ask("motion", index, h, b, 18)
        if m == None:
            return ask("motion", index, h, b, 18)
        if m.get("last") == "placed" and m.get("held") == False and m.get("lifted") == False:
            return stop
        if m.get("held") == True and m.get("lifted") == True:
            op = "lift"
        elif m.get("held") == True and m.get("lifted") == False:
            op = "grasp"
        elif m.get("held") != False or m.get("lifted") != False:
            return stop
        else:
            if not observed("pose", index, h) or o.get("pose") == None:
                return ask("pose", index, h, b, 18)
            if not observed("surface", index, h) or o.get("surface") == None:
                return ask("surface", index, h, b, 18)
            pose = o.get("pose")
            s = o.get("surface")
            x = pose.get("x")
            confidence = pose.get("confidence")
            offset = s.get("offset")
            limit = s.get("max_force")
            mu = s.get("mu_low")
            stiffness = s.get("stiffness")
            if x == None or confidence == None or offset == None or limit == None or mu == None or stiffness == None:
                return stop
            if confidence < 0.8 or limit <= 0 or mu <= 0 or stiffness <= 0 or b < 18:
                return stop
            return {"op": "approach", "x": x + offset}

    if op == "approach":
        s = o.get("surface")
        if s == None:
            return stop
        limit = s.get("max_force")
        stiffness = s.get("stiffness")
        if limit == None or stiffness == None or limit <= 0 or stiffness <= 0 or b < 16:
            return stop
        force = limit * 0.85
        if stiffness < 0.9:
            force = limit * 0.95
        if previous_force > 0:
            force = limit
            if previous_force >= limit:
                return stop
        return {"op": "grasp", "force": force}

    if op == "grasp":
        if not observed("contact", index, h) or o.get("contact") == None:
            return ask("contact", index, h, b, 13)
        c = o.get("contact")
        if c.get("valid") != True or c.get("force") == None or c.get("force") <= 0:
            return stop
        if not observed("motion", index, h) or o.get("motion") == None:
            return ask("motion", index, h, b, 12)
        m = o.get("motion")
        if m.get("held") != True or b < 12:
            return stop
        if m.get("last") == "slipped" or m.get("last") == "dropped":
            return stop
        if m.get("lifted") == True:
            op = "lift"
        elif m.get("lifted") == False:
            return {"op": "lift"}
        else:
            return stop

    if op == "lift":
        if not observed("motion", index, h) or o.get("motion") == None:
            return ask("motion", index, h, b, 9)
        m = o.get("motion")
        if m.get("held") != True or m.get("lifted") != True or b < 9:
            return stop
        if m.get("last") == "slipped" or m.get("last") == "dropped":
            return stop
        if not observed("pose", index, h) or o.get("pose") == None:
            return ask("pose", index, h, b, 8)
        p = o.get("pose")
        if p.get("x") == None or p.get("confidence") == None or p.get("confidence") < 0.8:
            return stop
        if abs(p.get("x") - station) <= 2:
            return {"op": "place"} if b >= 4 else stop
        return {"op": "carry", "x": station, "speed": 10}

    if op == "carry":
        if not observed("motion", index, h) or o.get("motion") == None:
            return ask("motion", index, h, b, 5)
        m = o.get("motion")
        if m.get("held") != True or m.get("lifted") != True:
            return stop
        if m.get("last") == "slipped" or m.get("last") == "dropped":
            return stop
        if not observed("pose", index, h) or o.get("pose") == None:
            return ask("pose", index, h, b, 4)
        p = o.get("pose")
        if p.get("x") == None or p.get("confidence") == None or p.get("confidence") < 0.8:
            return stop
        if abs(p.get("x") - station) > 2 or b < 4:
            return stop
        return {"op": "place"}
    return stop
