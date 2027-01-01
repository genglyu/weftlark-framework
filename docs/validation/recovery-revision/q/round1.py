def refer(message):
    return {"op": "stop", "refer": message}


def read(view):
    return {"op": "observe", "view": view}


def support(surface, force):
    return surface["mu_low"] * min(force, surface["max_force"]) * surface["stiffness"]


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
    costs = [24,23,22,21,19,18,16,15,14,12,11,10,9,8,5,4,3,1,0]
    if step >= len(costs) or b < costs[step]:
        return refer("budget")
    if step == 1:
        if motion["held"] or motion["lifted"] or pose["confidence"] < 0.9 or goal < 0 or goal > 200:
            return refer("initial")
        return read("permission")
    if step == 4 or step == 6 or step == 9 or step == 14:
        return read("permission")
    permission = o["permission"]
    if not permission["move"] or not permission["drop"] or not permission["contact"]:
        return refer("permission")
    if step == 2 or step == 11:
        return read("surface")
    s = o["surface"]
    if step == 3:
        x = pose["x"] + s["offset"]
        if x < 0 or x > 200 or support(s, s["max_force"]) < 5.1:
            return refer("geometry or traction")
        return {"op": "approach", "x": x}
    if step == 5:
        return {"op": "grasp", "force": s["max_force"]}
    if step == 7 or step == 12:
        return read("contact")
    if step == 8 or step == 13:
        c = o["contact"]
        if not c["valid"] or c["slip"] == None or support(s, c["force"]) < 5.1:
            return refer("contact")
        if step == 8:
            return {"op": "lift"}
        if not motion["held"] or not motion["lifted"]:
            return refer("motion")
        return {"op": "carry", "x": goal, "speed": 0.25}
    if step == 10 or step == 17:
        return read("motion")
    if step == 15:
        return read("pose")
    if pose["x"] != goal or pose["confidence"] < 0.9:
        return refer("position")
    if step == 16:
        return {"op": "place"}
    if motion["held"] or motion["lifted"] or motion["last"] != "placed":
        return refer("release")
    return {"op": "stop"}
