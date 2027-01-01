# Informed feasibility control, not an author submission. Same visible ctx and API.
# Predictions assume the existing constant-rate family and the bench's fixed
# identity and permissions. A forecast of a future reading never releases a leg.


def stop(reason):
    return {"op": "stop", "refer": reason}


def read(view):
    return {"op": "observe", "view": view}


def ppm(x):
    return (x * 1000000 + 0.5) // 1


def reach(surface, initial, force, moved):
    # 1 mm/s, 1 mN margin. Round the lower endpoint outward, compare in ppm.
    low = ppm(surface["mu_low"])
    stiff = (surface["stiffness"] * 1000 + 0.5) // 1
    weight = force * 1000 * stiff
    budget = (low * weight - 4526 * 1000000000) // weight
    if budget < 0:
        return 0
    slope = 30000
    if moved > 0:
        span = ppm(initial["mu_high"]) - low
        if span < 0:
            return 0
        if span == 0:
            return 200
        return min(200, max(budget // slope, (budget * moved) // span))
    return min(200, budget // slope)


def plausible(surface, force, remaining, legs):
    # Decline before taking custody if even unchanged readings would not
    # finish within this strategy's budget. Later readings are still mandatory.
    moved = 0
    for i in range(legs):
        moved = moved + reach(surface, surface, force, moved)
        if moved >= remaining:
            return True
    return False


def choose(ctx):
    history = ctx["history"]
    ob = ctx["observations"]
    station = ctx["station"]
    balance = ctx["budget"]
    start = None
    prior = False
    for i in range(len(history)):
        s = history[i]
        if s["result"]["status"] == "placed":
            if start is not None:
                if i == len(history) - 1:
                    return read("motion")
                m = ob["motion"]
                if m["held"] or m["lifted"] or m["last"] != "placed":
                    return stop("check release")
            return {"op": "stop"}
        if start is None and s["action"]["op"] == "carry":
            prior = True
        if start is None and s["result"].get("view") == "identity":
            start = i
    if start is None:
        if balance < 18:
            return stop("cost")
        return read("identity")
    t = len(history) - start
    o = ob["pose"]
    x = o["x"]
    m = ob["motion"]
    ident = ob["identity"]
    if not ident["valid"] or ident["match"] != "yes" or o["confidence"] < 0.9:
        return stop("identity")
    if t == 1:
        return read("permission")
    perm = ob["permission"]
    if not perm["move"] or not perm["contact"] or not perm["drop"]:
        return stop("permission")
    if t == 2:
        return read("surface")
    for i in range(start, len(history)):
        if history[i]["result"]["status"] != "ok":
            return stop("failed operation")
    base = history[start + 2]["result"]["value"]
    f = base["max_force"]
    if t == 3:
        if x >= station or m["lifted"] or m["held"] or not 0 <= x + base["offset"] <= 200:
            return stop("entry")
        if reach(base, base, f, 0) < 1:
            return stop("no first step")
        # With earlier transport the receiver retains a paid baseline.
        # A direct proposal then relies on its independent admission check.
        legs = 1 + (balance - 15) // 5
        if not prior and not plausible(base, f, station - x, legs):
            return stop("cost or support")
        return {"op": "approach", "x": x + base["offset"]}
    if t == 4:
        return {"op": "grasp", "force": f}
    if t == 5:
        return read("contact")
    contact = ob["contact"]
    if not contact["valid"] or contact["force"] != f:
        return stop("force")
    if t == 6:
        return {"op": "lift"}
    if t == 7:
        return read("motion")
    if not m["held"] or not m["lifted"]:
        return stop("custody")
    last = history[-1]
    if last["action"]["op"] == "carry":
        return read("pose")
    if last["result"].get("view") == "pose":
        if x != history[-2]["action"]["x"]:
            return stop("position")
        if x == station:
            return {"op": "place"}
        return read("surface")
    # Monotone motion only. x is from pose, never the carry acknowledgement.
    moved = x - (history[start + 3]["action"]["x"] - base["offset"])
    d = station - x
    if not prior:
        d = min(d, reach(ob["surface"], base, f, moved))
    if d <= 0 or balance < 7 or (x + d < station and balance < 12):
        return stop("request continued support")
    return {"op": "carry", "x": x + d, "speed": 1}
