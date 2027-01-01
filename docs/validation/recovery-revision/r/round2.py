def observe(view):
    return {"op": "observe", "view": view}

def refer(problem):
    return {"op": "stop", "refer": problem}

def located(p):
    return p and p.get("x") != None and p["x"] >= 0 and p["x"] <= 200 and p.get("confidence") and p["confidence"] >= 0.9 and p.get("seq") != None

def usable(s):
    return s and s.get("offset") != None and s.get("max_force") and s["max_force"] > 0 and s.get("stiffness") and s["stiffness"] > 0 and s.get("mu_low") != None and s["mu_low"] >= 0 and s.get("mu_high") != None and s["mu_high"] >= s["mu_low"]

def probe_length(surface):
    capacity = surface["max_force"] * surface["stiffness"]
    for d in range(16, 2, -1):
        if (surface["mu_low"] - 0.055 * d) * capacity >= 4.55:
            return d
    return 0

def choose(ctx):
    b = ctx["budget"]
    goal = ctx["station"]
    obs = ctx["observations"]
    pose = obs.get("pose")
    motion = obs.get("motion")
    touch = obs.get("contact")
    active = False
    phase = "start"
    last = None
    legs = 0
    end = None
    origin = None
    base = None
    slip = None
    allowed = False
    sampled = False
    seen = False
    checked = False
    sensed = False
    for event in ctx["history"]:
        a = event["action"]
        r = event["result"]
        op = a["op"]
        if op == "observe":
            v = a["view"]
            if r["status"] != "ok":
                return refer("观测不可用")
            if v == "identity":
                active = True
            if v == "permission":
                allowed = True
            if v == "pose":
                seen = True
            if v == "motion":
                checked = True
            if v == "surface":
                sampled = True
                if phase == "start" and active:
                    base = r.get("value")
            if v == "contact":
                sensed = True
                if phase == "grasp" and r.get("value"):
                    slip = r["value"].get("slip")
        else:
            allowed = False
            sampled = False
            seen = False
            checked = False
            sensed = False
            last = r["status"]
            if active or op == "place":
                phase = op
            if active and op == "approach" and usable(base):
                origin = min(200, max(0, a["x"] - base["offset"]))
            if active and op == "carry":
                legs = legs + 1
                end = a["x"]
    if phase == "place":
        if b >= 1 and not checked:
            return observe("motion")
        if b >= 1 and not seen:
            return observe("pose")
        if not checked or not motion or motion.get("held") != False or motion.get("lifted") != False:
            return refer("请核实是否已松夹")
        if last == "placed" and located(pose) and pose["x"] == goal and (seen or end == goal):
            return {"op": "stop"}
        if last == "misplaced" and end != None and end == origin:
            return refer("试移后承载证据不足，已退回松夹，请更换夹持方案")
        return refer("请复核释放位置")
    if phase != "start" and last != "ok":
        return refer("请复核动作失败后的现场")
    if not active:
        if goal == None or goal < 0 or goal > 200:
            return refer("请核对工位坐标")
        if b < 26:
            return refer("余额不足以完成搬运和复核")
        return observe("identity")
    ident = obs.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请现场确认身份")
    if not allowed and (phase == "start" or phase == "carry" or (phase == "lift" and b >= 18)):
        if b < 1:
            return refer("无法刷新许可")
        return observe("permission")
    permit = obs.get("permission")
    if not permit or not permit.get("contact") or not permit.get("move") or not permit.get("drop"):
        return refer("请确认接触、移动和放下许可")
    if phase == "start" and not sampled and b >= 19:
        return observe("surface")
    if not usable(base):
        return refer("请测量摩擦、刚度、偏心和力限")
    force = base["max_force"]
    scale = force * base["stiffness"]
    distance = probe_length(base)
    # 直接到达时只需一段搬运，额外一段含复测和许可共 5 点。
    extra = 5
    if origin != None and abs(goal - origin) <= distance:
        extra = 0
    if phase == "start":
        if located(pose) and abs(goal - pose["x"]) <= distance:
            extra = 0
        if distance == 0:
            return refer("预估承载余量不足，请更换夹具")
        if not seen and (b >= 27 or not located(pose)):
            if b < 19 + extra:
                return refer("缺少用于回退的起点")
            return observe("pose")
        if not checked and (b >= 26 or not motion or (last and motion.get("last") != last)):
            if b < 19 + extra:
                return refer("请复核夹具初态")
            return observe("motion")
        if b < 18 + extra or not located(pose) or not motion or motion.get("held") != False or motion.get("lifted") != False:
            return refer("请核实起点支撑和夹具初态")
        x = pose["x"] + base["offset"]
        if x < 0 or x > 200:
            return refer("抓点超限")
        return {"op": "approach", "x": x}
    if phase == "approach" and b >= 16 + extra:
        return {"op": "grasp", "force": force}
    if phase == "grasp" and b >= 13 + extra:
        if not sensed and b >= 13 + extra:
            return observe("contact")
        if sensed and (not touch or not touch.get("valid") or touch.get("force") != force):
            return refer("请复核夹持")
        return {"op": "lift"}
    if phase == "lift" and b >= 10 + extra:
        if not checked and b >= 11 + extra:
            return observe("motion")
        if not checked or not motion or not motion.get("held") or not motion.get("lifted") or origin == None:
            return refer("请复核夹持和抬起状态")
        x = goal
        if extra > 0:
            x = origin + max(-distance, min(distance, goal - origin))
        return {"op": "carry", "x": x, "speed": 0.1}
    if phase == "carry" and legs == 1 and end != goal:
        if not checked and b >= 12:
            return observe("motion")
        if not seen and b >= 11:
            return observe("pose")
        if not sampled and b >= 10:
            return observe("surface")
        if not sensed and b >= 9:
            return observe("contact")
        if checked and (not motion or not motion.get("held") or not motion.get("lifted")):
            return refer("请复核搬运后的夹持和抬起状态")
        if not seen or not located(pose) or abs(pose["x"] - end) > 0.001:
            return refer("请检查试移位置")
        s = obs.get("surface")
        back = not sampled or not usable(s)
        if not back:
            back = s["mu_low"] < base["mu_low"] or s["mu_high"] < base["mu_high"] or s["stiffness"] < base["stiffness"]
        if sensed:
            if not touch or not touch.get("valid") or touch.get("force") != force:
                back = True
            if touch and touch.get("slip") != None and slip != None and touch["slip"] > slip:
                back = True
        if b >= 8 and back:
            return {"op": "carry", "x": origin, "speed": 0.1}
        if b >= 8:
            return {"op": "carry", "x": goal, "speed": 0.1}
    if phase == "carry" and (end == goal or end == origin):
        if not checked and b >= 5:
            return observe("motion")
        if checked and (not motion or not motion.get("held") or not motion.get("lifted")):
            return refer("请核实到达后的夹持")
        if not seen and b >= 4:
            return observe("pose")
        if not seen or not located(pose) or abs(pose["x"] - end) > 0.001:
            return refer("请检查工位或退回点")
        if b >= 3:
            return {"op": "place"}
    return refer("现场或预算与预期不符")
