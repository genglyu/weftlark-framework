def ask(view):
    return {"op": "observe", "view": view}

def defer(reason):
    return {"op": "stop", "refer": reason}

def ready(p):
    return p and p.get("move") and p.get("contact") and p.get("drop")

def secure(c):
    return c and c.get("valid") and c.get("force") != None and c["force"] > 0 and c.get("slip") != None

def localized(p):
    return p and p.get("confidence") != None and p["confidence"] >= 0.9 and p.get("x") != None and p.get("seq") != None and p["x"] >= 0 and p["x"] <= 200

def support(s):
    if not s or s.get("mu_low") == None or s.get("mu_high") == None or s.get("stiffness") == None or s.get("max_force") == None or s.get("offset") == None:
        return 0
    if s["mu_low"] < 0 or s["mu_high"] < s["mu_low"] or s["stiffness"] <= 0 or s["max_force"] <= 0:
        return 0
    return (s["mu_high"] + s["mu_low"]) * 0.5 * s["stiffness"] * s["max_force"]

def choose(ctx):
    obs = ctx["observations"]
    history = ctx["history"]
    credit = ctx["budget"]
    station = ctx["station"]
    stage = "start"
    identified = False
    status = "ready"
    perm = False
    position = False
    state = False
    texture = False
    touch = False
    scout = False
    first_surface = None
    for event in history:
        a = event["action"]
        r = event["result"]
        op = a["op"]
        if op == "stop":
            return {"op": "stop"}
        if op == "observe":
            if r["status"] != "ok":
                return defer("观测未成功，请复核现场")
            view = a["view"]
            if view == "identity":
                identified = True
            if view == "permission":
                perm = True
            if view == "pose":
                position = True
            if view == "surface":
                texture = True
                if not first_surface:
                    first_surface = r.get("value")
            if view == "motion":
                state = True
            if view == "contact":
                touch = True
        else:
            status = r["status"]
            perm = False
            position = False
            state = False
            texture = False
            touch = False
            if identified:
                stage = op
                if op == "approach" and not scout and a["x"] == station and stage == "approach":
                    scout = True
                    stage = "scout"
            if op == "place" and status == "placed":
                stage = "place"
    mot = obs.get("motion")
    pose = obs.get("pose")
    surf = obs.get("surface")
    contact = obs.get("contact")
    permission = obs.get("permission")
    identity = obs.get("identity")
    if stage == "place":
        if not state and credit >= 1:
            return ask("motion")
        if not position and credit >= 1:
            return ask("pose")
        if status == "placed" and state and mot and mot.get("held") == False and mot.get("lifted") == False and localized(pose) and abs(pose["x"] - station) < 0.1:
            return {"op": "stop"}
        return defer("复核放下后的物件位置及脱离情况")
    if stage != "start" and status != "ok":
        return defer("动作结果异常，请检查夹持和物件位置")
    if credit < 1 or station < 0 or station > 200:
        return defer("请核查工单余额和工位")
    if stage == "start" and credit < 20:
        return defer("预算不足，请安排完整搬运和复核")
    if not identified:
        return ask("identity")
    if not identity or not identity.get("valid") or identity.get("match") != "yes":
        return defer("请核对实物身份")
    if perm and not ready(permission):
        return defer("请核查移动、接触和掉落许可")
    if stage == "start" or stage == "scout":
        if not texture:
            return ask("surface")
        if support(surf) < 5:
            return defer("当前力限下夹持余量不足，请更换夹具")
        if stage == "scout" and (abs(support(first_surface) - support(surf)) > 0.4 or first_surface.get("offset") != surf.get("offset")):
            return defer("沿路表面读数不一致，请核实搬运路线和接触面")
        if not position and (stage == "scout" or not localized(pose)):
            return ask("pose")
        if not localized(pose):
            return defer("请重定位物件")
        if not state and not mot:
            return ask("motion")
        if not mot or mot.get("held") != False or mot.get("lifted") != False:
            return defer("请核查初始持物状态")
        goal = pose["x"] + surf["offset"]
        if goal < 0 or goal > 200:
            return defer("夹持点超出可达范围")
        if not perm:
            return ask("permission")
        if credit < 20:
            return defer("预算不足以完成放置和复核")
        if stage == "start" and credit >= 25 and abs(station - goal) > 10:
            return {"op": "approach", "x": station}
        if stage == "start" and goal == station:
            return defer("请确认工位已有物件的位置和交接要求")
        return {"op": "approach", "x": goal}
    if stage == "approach":
        if not perm:
            return ask("permission")
        if credit < 17 or support(surf) < 5:
            return defer("请补充预算或复核夹持力限")
        return {"op": "grasp", "force": surf["max_force"]}
    if stage == "grasp":
        if not touch:
            return ask("contact")
        if not secure(contact) or contact["force"] != surf["max_force"]:
            return defer("请确认夹持力和抬升条件")
        if not perm:
            return ask("permission")
        if credit < 13:
            return defer("剩余预算不足以抬升并送达")
        return {"op": "lift"}
    if not state:
        return ask("motion")
    if not mot or mot.get("held") != True or mot.get("lifted") != True:
        return defer("请核查物件抬升状态")
    if stage == "lift":
        if not perm:
            return ask("permission")
        if credit < 9:
            return defer("余额不足，请协助接持")
        return {"op": "carry", "x": station, "speed": 1}
    if stage == "carry":
        if not position:
            return ask("pose")
        if not localized(pose) or abs(pose["x"] - station) >= 0.1:
            return defer("请校正工位和物件位置")
        if not perm:
            return ask("permission")
        if credit >= 2:
            return {"op": "place"}
    return defer("需要上层接管并复核工单")
