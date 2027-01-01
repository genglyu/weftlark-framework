def refer(message):
    return {"op": "stop", "refer": message}


def read(view):
    return {"op": "observe", "view": view}


def margin(surface, force):
    load = min(force, surface["max_force"]) * surface["stiffness"]
    if load <= 0:
        return -1
    return surface["mu_low"] - 5.01 / load


def probe(reserve, length, width, previous):
    if previous and reserve >= 0.0075 * length:
        return length
    d = 0
    for i in range(1, 201):
        if i * 0.024 <= reserve and i <= length:
            d = i
    if d == 0 or reserve * d <= width * (length - d):
        return 0
    return d


def choose(ctx):
    o = ctx["observations"]
    h = ctx["history"]
    b = ctx["budget"]
    goal = ctx["station"]
    motion = o["motion"]
    pose = o["pose"]
    start = len(h)
    for i in range(len(h)):
        if h[i]["action"].get("view") == "identity" and start == len(h):
            start = i
    step = len(h) - start
    if step == 0:
        if b < 3:
            return refer("budget")
        return read("identity")
    last = h[len(h)-1]["result"]
    if last["status"] != "ok" and last["status"] != "placed":
        return refer("execution")
    if not o["identity"]["valid"] or o["identity"]["match"] != "yes":
        return refer("identity")
    if motion["last"] == "placed" and step < 4:
        if step == 1:
            return read("motion")
        if step == 2:
            return read("pose")
        if not motion["held"] and not motion["lifted"] and pose["x"] == goal:
            return {"op": "stop"}
        return refer("placement")
    if step == 1:
        if b < 20:
            return refer("budget")
        if motion["held"] or motion["lifted"] or pose["confidence"] < 0.9 or goal < 0 or goal > 200:
            return refer("initial")
        return read("permission")
    if step == 5 or step == 7 or step == 9 or step == 12:
        return read("permission")
    permission = o["permission"]
    if not permission["move"] or not permission["drop"] or not permission["contact"]:
        return refer("permission")
    if step == 2:
        return read("pose")
    if step == 3:
        return read("surface")
    first = h[start+3]["result"]["value"]
    origin = h[start+2]["result"]["value"]["x"]
    s = o["surface"]
    if step < 13:
        distance = abs(goal-origin)
        previous = False
        for j in range(start):
            if h[j]["action"]["op"] == "carry" and h[j]["result"]["status"] == "dropped":
                previous = True
        d = probe(margin(first,first["max_force"]),distance,first["mu_high"]-first["mu_low"],previous)
        if step == 4:
            x = origin + first["offset"]
            if pose["confidence"] < 0.9 or x < 0 or x > 200 or d == 0:
                return refer("geometry or traction")
            if b < 17 or (d < distance and b < 24):
                return refer("budget")
            return {"op": "approach", "x": x}
        if step == 6:
            return {"op": "grasp", "force": first["max_force"]}
        if step == 8:
            return {"op": "lift"}
        if step == 10:
            return read("contact")
        c = o["contact"]
        if not c["valid"] or c["slip"] == None or margin(first,c["force"]) < 0:
            return refer("contact")
        if goal < origin:
            d = -d
        return {"op": "carry", "x": origin+d, "speed": 0.10}
    waypoint = h[start+11]["action"]["x"]
    phase = step - 13
    if waypoint != goal:
        if phase == 0:
            return read("pose")
        if phase == 1:
            return read("surface")
        if phase == 2:
            return read("contact")
        if phase == 3:
            if pose["x"] != waypoint or pose["confidence"] < 0.9:
                return refer("waypoint")
            c = o["contact"]
            if not c["valid"] or c["slip"] == None:
                return refer("grip after move")
            loss = max(0,first["mu_high"] - s["mu_low"])
            if margin(s,c["force"]) * abs(waypoint - origin) < loss * abs(goal-waypoint):
                return refer("wear")
            return {"op": "carry", "x": goal, "speed": 0.10}
        if phase == 4:
            return read("permission")
        phase = phase - 5
    if phase == 0:
        return read("pose")
    if pose["x"] != goal or pose["confidence"] < 0.9:
        return refer("position")
    if phase == 1:
        return {"op": "place"}
    if phase == 2:
        if b > 0:
            return read("motion")
        return {"op": "stop"}
    if motion["held"] or motion["lifted"] or motion["last"] != "placed":
        return refer("release")
    return {"op": "stop"}
