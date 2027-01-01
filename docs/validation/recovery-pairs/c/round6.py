def ask(name):
    return {"op": "observe", "view": name}

def halt(reason):
    return {"op": "stop", "refer": reason}

def choose(ctx):
    obs = ctx["observations"]
    budget = ctx["budget"]
    goal = ctx["station"]
    phase = "start"
    status = ""
    running = False
    permit = False
    base = None
    slip = None
    legs = 0
    origin = None
    measured = False
    fresh = False
    lastx = None
    touched = False
    seen = False
    viewed = False
    for event in ctx["history"]:
        action = event["action"]
        op = action["op"]
        result = event["result"]
        if op == "observe":
            view = action["view"]
            if result["status"] != "ok":
                return halt("观测失效")
            if view == "identity":
                running = True
            if view == "permission":
                permit = True
            if running and view == "surface" and legs == 0:
                base = result.get("value")
            if running and view == "contact" and legs == 0 and result.get("value"):
                slip = result["value"].get("slip")
            if view == "surface":
                measured = True
                fresh = True
            if view == "pose":
                seen = True
            if view == "motion":
                viewed = True
            if view == "contact":
                touched = True
        else:
            permit = False
            fresh = False
            seen = False
            viewed = False
            touched = False
            if running and op == "approach" and base:
                origin = action["x"] - base["offset"]
            if running and op == "carry":
                legs = legs + 1
                lastx = action.get("x")
            if running or op == "place":
                phase = op
                status = result["status"]
    if phase == "place":
        if budget >= 1 and not viewed:
            return ask("motion")
        if budget >= 1 and not seen:
            return ask("pose")
        m = obs.get("motion")
        p = obs.get("pose")
        if status == "placed" and viewed and m and m.get("held") == False and p and p.get("x") == goal:
            return {"op": "stop"}
        if lastx == origin and viewed and m and m.get("held") == False:
            return halt("沿程摩擦下降，已在原位释放，需更换夹持方案")
        return halt("核对放置位置和释放结果")
    if phase != "start" and status != "ok":
        return halt("复查动作失败后的物件和现场")
    if not running:
        if budget < 25:
            return halt("余额不足以操作及复核")
        return ask("identity")
    ident = obs.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return halt("请确认身份")
    if not permit:
        return ask("permission")
    perm = obs.get("permission")
    if not perm or not perm.get("move") or not perm.get("drop") or not perm.get("contact"):
        return halt("请核对许可")
    if not measured:
        return ask("surface")
    s = obs.get("surface")
    if not s or not s.get("max_force") or not s.get("stiffness") or s.get("offset") == None or s.get("mu_low") == None or s.get("mu_high") == None:
        return halt("请复核抓取条件")
    force = s["max_force"]
    support = force * s["stiffness"] * (s["mu_low"] + s["mu_high"]) / 2
    if force <= 0 or (phase != "carry" and support < 5.1):
        return halt("预估承载余量不足")
    if phase == "start":
        if budget >= 26 and not seen:
            return ask("pose")
        if budget >= 26 and not viewed:
            return ask("motion")
        m = obs.get("motion")
        p = obs.get("pose")
        if not m or m.get("held") != False or m.get("lifted") != False:
            return halt("检查夹持现状")
        if not p or p.get("x") == None or not p.get("confidence") or p["confidence"] < 0.9:
            return halt("请复核位置")
        x = p["x"] + s["offset"]
        if x < 0 or x > 200 or goal < 0 or goal > 200:
            return halt("位置超出范围")
        return {"op": "approach", "x": x}
    if phase == "approach":
        return {"op": "grasp", "force": force}
    if phase == "grasp":
        if not touched:
            return ask("contact")
        c = obs.get("contact")
        if not c or not c.get("valid") or c.get("force") != force or c.get("slip") == None:
            return halt("复查接触和抬起条件")
        return {"op": "lift"}
    if phase == "carry" and legs == 1 and lastx != goal:
        if not touched:
            return ask("contact")
        if not fresh:
            return ask("surface")
        c = obs.get("contact")
        if not c or not c.get("valid") or c.get("force") != force or c.get("slip") == None:
            return halt("起步后夹持证据不足")
        if c["slip"] > slip or s["mu_low"] < base["mu_low"] or s["mu_high"] < base["mu_high"]:
            return {"op": "carry", "x": origin, "speed": 1}
        return {"op": "carry", "x": goal, "speed": 1}
    if phase == "carry":
        if not seen:
            return ask("pose")
        p = obs.get("pose")
        if not p or p.get("x") != lastx or (lastx != goal and lastx != origin) or not p.get("confidence") or p["confidence"] < 0.9:
            return halt("请核实工位位置")
        return {"op": "place"}
    if not viewed:
        return ask("motion")
    m = obs.get("motion")
    if not m or not m.get("held"):
        return halt("未证明夹持")
    if not m.get("lifted"):
        return halt("未证明抬起")
    if phase == "lift":
        if budget >= 14:
            x = obs["pose"]["x"]
            return {"op": "carry", "x": x + min(1, max(-1, goal - x)), "speed": 1}
        return {"op": "carry", "x": goal, "speed": 1}
    return halt("请核实任务进度")
