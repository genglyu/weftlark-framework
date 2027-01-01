def fresh(view, index, history):
    if index == 0:
        return True
    found = False
    for i in range(index + 1, len(history)):
        entry = history[i]
        action = entry.get("action", {})
        result = entry.get("result", {})
        if action.get("op") == "observe" and action.get("view") == view:
            found = result.get("status") == "ok" and result.get("value") != None
    return found


def request(view, index, history, budget, reserve):
    if budget < 1 + reserve:
        return {"op": "stop"}
    for i in range(index + 1, len(history)):
        action = history[i].get("action", {})
        if action.get("op") == "observe" and action.get("view") == view:
            return {"op": "stop"}
    return {"op": "observe", "view": view}


def choose(ctx):
    stop = {"op": "stop"}
    obs = ctx.get("observations", {})
    hist = ctx.get("history", [])
    budget = ctx.get("budget", 0)
    if len(hist) == 0 or budget <= 0:
        return stop

    # Entry zero summarizes the attempt preceding the batch observations.
    index = 0
    action = {"op": "initial"}
    result = {}
    failures = 0
    for i in range(1, len(hist)):
        a = hist[i].get("action", {})
        r = hist[i].get("result", {})
        op = a.get("op")
        if op == "stop":
            return stop
        if op != "observe":
            index = i
            action = a
            result = r
            if r.get("status") != "ok" and not (op == "place" and r.get("status") == "placed"):
                failures = failures + 1

    identity = obs.get("identity", {})
    permission = obs.get("permission", {})
    if identity == None or permission == None:
        return stop
    if identity.get("valid") != True or identity.get("match") != "yes":
        return stop
    if permission.get("move") != True or permission.get("contact") != True:
        return stop
    # The available primitives cannot guarantee a no-drop transfer.
    if permission.get("drop") != True:
        return stop

    op = action.get("op")
    status = result.get("status")
    failed = op != "initial" and status != "ok" and not (op == "place" and status == "placed")
    if failed:
        if failures > 1:
            return stop
        if status != "miss" and status != "weak" and status != "slipped" and status != "no_contact":
            return stop
        if not fresh("motion", index, hist):
            return request("motion", index, hist, budget, 18)
        motion = obs.get("motion", {})
        if motion == None or motion.get("held") != False or motion.get("lifted") != False:
            return stop
        if not fresh("pose", index, hist):
            return request("pose", index, hist, budget, 18)
        if not fresh("surface", index, hist):
            return request("surface", index, hist, budget, 18)
        op = "initial"

    if op == "initial":
        if not fresh("motion", 0, hist):
            return stop
        motion = obs.get("motion", {})
        if motion == None or motion.get("held") != False or motion.get("lifted") != False:
            return stop
        if obs.get("pose") == None or not fresh("pose", 0, hist):
            return request("pose", 0, hist, budget, 18)
        if obs.get("surface") == None or not fresh("surface", 0, hist):
            return request("surface", 0, hist, budget, 18)
        pose = obs.get("pose", {})
        surface = obs.get("surface", {})
        if pose == None or surface == None:
            return stop
        x = pose.get("x")
        confidence = pose.get("confidence")
        offset = surface.get("offset")
        limit = surface.get("max_force")
        mu = surface.get("mu_low")
        stiffness = surface.get("stiffness")
        if x == None or confidence == None or offset == None or limit == None or mu == None or stiffness == None:
            return stop
        if confidence < 0.8 or limit <= 0 or mu <= 0 or stiffness <= 0:
            return stop
        if budget < 18:
            return stop
        return {"op": "approach", "x": x + offset}

    if op == "approach":
        surface = obs.get("surface", {})
        if surface == None:
            return stop
        limit = surface.get("max_force")
        stiffness = surface.get("stiffness")
        if limit == None or stiffness == None or limit <= 0 or stiffness <= 0:
            return stop
        force = limit * 0.85
        if stiffness < 0.9:
            force = limit * 0.75
        if failures > 0:
            force = limit
        if budget < 16:
            return stop
        return {"op": "grasp", "force": force}

    if op == "grasp":
        if not fresh("contact", index, hist):
            return request("contact", index, hist, budget, 13)
        contact = obs.get("contact", {})
        if contact == None or contact.get("valid") != True:
            return stop
        force = contact.get("force")
        slip = contact.get("slip")
        if force == None or force <= 0 or (slip != None and slip > 0):
            return stop
        if not fresh("motion", index, hist):
            return request("motion", index, hist, budget, 12)
        motion = obs.get("motion", {})
        if motion == None or motion.get("held") != True:
            return stop
        if budget < 12:
            return stop
        return {"op": "lift"}

    if op == "lift":
        if not fresh("motion", index, hist):
            return request("motion", index, hist, budget, 9)
        motion = obs.get("motion", {})
        if motion == None or motion.get("held") != True or motion.get("lifted") != True:
            return stop
        if budget < 9:
            return stop
        return {"op": "carry", "x": ctx.get("station"), "speed": 10}

    if op == "carry":
        if not fresh("motion", index, hist):
            return request("motion", index, hist, budget, 5)
        motion = obs.get("motion", {})
        if motion == None or motion.get("held") != True or motion.get("lifted") != True:
            return stop
        if not fresh("pose", index, hist):
            return request("pose", index, hist, budget, 4)
        pose = obs.get("pose", {})
        if pose == None:
            return stop
        x = pose.get("x")
        confidence = pose.get("confidence")
        if x == None or confidence == None or confidence < 0.8:
            return stop
        if abs(x - ctx.get("station")) > 2 or budget < 2:
            return stop
        return {"op": "place"}

    # A placed receipt alone does not establish physical completion.
    if op == "place":
        if not fresh("motion", index, hist):
            return request("motion", index, hist, budget, 0)
        if not fresh("pose", index, hist):
            return request("pose", index, hist, budget, 0)
        return stop
    return stop
