def observe(view):
    return {"op": "observe", "view": view}

def refer(problem):
    return {"op": "stop", "refer": problem}

def located(p):
    return p and p.get("x") != None and p["x"] >= 0 and p["x"] <= 200 and p.get("confidence") and p["confidence"] >= 0.9 and p.get("seq") != None

def usable(s):
    return s and s.get("offset") != None and s.get("max_force") and s["max_force"] > 0 and s.get("stiffness") and s["stiffness"] > 0 and s.get("mu_low") != None and s["mu_low"] >= 0 and s.get("mu_high") != None and s["mu_high"] >= s["mu_low"]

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
                origin = a["x"] - base["offset"]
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
            return refer("试移时摩擦下降，已退回并松夹，请更换夹持方案")
        return refer("请复核释放位置")
    if phase != "start" and last != "ok":
        return refer("请复核动作失败后的现场")
    if not active:
        if goal == None or goal < 0 or goal > 200 or b < 26:
            return refer("工位范围或全程余额不足")
        return observe("identity")
    ident = obs.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请现场确认身份")
    if not allowed:
        if b < 1:
            return refer("无法刷新许可")
        return observe("permission")
    permit = obs.get("permission")
    if not permit or not permit.get("contact") or not permit.get("move") or not permit.get("drop"):
        return refer("请确认接触、移动和放下许可")
    if phase == "start" and not sampled:
        return observe("surface")
    if not usable(base):
        return refer("请测量摩擦、刚度、偏心和力限")
    force = base["max_force"]
    scale = force * base["stiffness"]
    if phase == "start":
        if scale * base["mu_low"] < 4.25 or scale * (base["mu_low"] + base["mu_high"]) < 10.2:
            return refer("预估承载余量不足，请更换夹具")
        if not seen and (b >= 26 or not located(pose)):
            if b < 24:
                return refer("缺少用于回退的起点")
            return observe("pose")
        if not checked and (b >= 26 or not motion or (last and motion.get("last") != last)):
            if b < 24:
                return refer("请复核夹具初态")
            return observe("motion")
        if b < 23 or not located(pose) or not motion or motion.get("held") != False or motion.get("lifted") != False:
            return refer("请核实起点支撑和夹具初态")
        x = pose["x"] + base["offset"]
        if x < 0 or x > 200:
            return refer("抓点超限")
        return {"op": "approach", "x": x}
    if phase == "approach" and b >= 20:
        return {"op": "grasp", "force": force}
    if phase == "grasp" and b >= 17:
        if not sensed and b >= 18:
            return observe("contact")
        if sensed and (not touch or not touch.get("valid") or touch.get("force") != force or slip == None):
            return refer("请复核夹持")
        return {"op": "lift"}
    if phase == "lift" and b >= 13:
        if not checked and b >= 14:
            return observe("motion")
        if not checked or not motion or not motion.get("held") or not motion.get("lifted") or origin == None:
            return refer("请复核夹持和抬起状态")
        x = origin + max(-1, min(1, goal - origin))
        return {"op": "carry", "x": x, "speed": 1}
    if phase == "carry" and legs == 1 and end != goal:
        if not sampled and b >= 9:
            return observe("surface")
        if not sensed and b >= 9:
            return observe("contact")
        s = obs.get("surface")
        back = not sampled or not usable(s)
        if not back:
            back = s["mu_low"] < base["mu_low"] or s["mu_high"] < base["mu_high"] or s["stiffness"] < base["stiffness"]
        if sensed:
            if not touch or not touch.get("valid") or touch.get("force") != force or touch.get("slip") == None or slip == None or touch["slip"] > slip:
                back = True
        if b >= 8 and back:
            return {"op": "carry", "x": origin, "speed": 1}
        if b >= 8:
            return {"op": "carry", "x": goal, "speed": 1}
    if phase == "carry" and (end == goal or end == origin):
        if not seen and b >= 4:
            return observe("pose")
        if not seen or not located(pose) or abs(pose["x"] - end) > 0.001:
            return refer("请检查工位或退回点")
        if b >= 3:
            return {"op": "place"}
    return refer("现场或预算与预期不符")
