def observe(view):
    return {"op": "observe", "view": view}

def refer(reason):
    return {"op": "stop", "refer": reason}

def authorized(p):
    return p and p.get("move") == True and p.get("contact") == True and p.get("drop") == True

def located(p):
    return p and p.get("x") != None and p.get("seq") != None and p.get("confidence") != None and p["x"] >= 0 and p["x"] <= 200 and p["confidence"] >= 0.9 and p["confidence"] <= 1

def supported(s):
    if not s or s.get("mu_low") == None or s.get("mu_high") == None or s.get("offset") == None or s.get("max_force") == None or s.get("stiffness") == None:
        return False
    if s["mu_low"] < 0 or s["mu_high"] < s["mu_low"] or s["max_force"] <= 0 or s["stiffness"] <= 0:
        return False
    scale = s["stiffness"] * s["max_force"]
    return s["mu_low"] * scale >= 4 and (s["mu_low"] + s["mu_high"]) * scale >= 10

def gripping(c, force):
    return c and c.get("valid") == True and c.get("force") == force and c.get("slip") != None and c["slip"] >= 0 and c["slip"] <= 0.55

def can_retry(status, s, goal, station, aim, grip, speed, endpoint):
    if status == "ready":
        return True
    if status == "dropped":
        return endpoint == station and speed != None and speed >= 10 and s["mu_low"] * s["max_force"] * s["stiffness"] >= 5
    if grip == None or grip <= 0 or grip >= s["max_force"]:
        return False
    nominal = grip * s["mu_high"]
    if status == "slipped":
        return nominal * s["stiffness"] <= 4
    if status == "weak":
        return nominal <= 3
    if status == "miss":
        return nominal <= 3 and aim != None and abs(aim - goal) > 2
    return False

def choose(ctx):
    obs = ctx["observations"]
    credit = ctx["budget"]
    station = ctx["station"]
    status = "ready"
    stage = "start"
    identified = False
    recent_id = False
    perm = False
    touch = False
    state = False
    position = False
    texture = False
    aim = None
    grip = None
    speed = None
    endpoint = None
    for entry in ctx["history"]:
        action = entry["action"]
        result = entry["result"]
        op = action["op"]
        if op == "stop":
            return {"op": "stop"}
        if op == "observe":
            if result.get("status") != "ok" or result.get("value") == None:
                return refer("观测失效，请核查现场与物件状态")
            view = action["view"]
            if view == "identity":
                identified = True
                recent_id = True
            if view == "permission":
                perm = True
            if view == "surface":
                texture = True
            if view == "contact":
                touch = True
            if view == "motion":
                state = True
            if view == "pose":
                position = True
        else:
            status = result.get("status")
            recent_id = False
            perm = False
            touch = False
            state = False
            position = False
            texture = False
            if op == "approach":
                aim = action.get("x")
            if op == "grasp":
                grip = action.get("force")
            if op == "carry":
                speed = action.get("speed")
                endpoint = action.get("x")
            if identified:
                stage = op
            if op == "place" and status == "placed":
                stage = "place"
    mot = obs.get("motion")
    pose = obs.get("pose")
    surf = obs.get("surface")
    identity = obs.get("identity")
    contact = obs.get("contact")
    if station == None or station < 0 or station > 200:
        return refer("请核对目标工位")
    if stage == "place":
        if not state and credit >= 1:
            return observe("motion")
        if not position and credit >= 1:
            return observe("pose")
        if status == "placed" and state and mot and mot.get("held") == False and mot.get("lifted") == False and position and located(pose) and abs(pose["x"] - station) < 0.1:
            return {"op": "stop"}
        return refer("请复核放置位置和物件脱离情况")
    if stage != "start" and status != "ok":
        return refer("动作结果异常，请核实物件位置及夹持情况")
    if credit < 1:
        return refer("余额不足，请协调接续")
    if not identified:
        if credit < 24:
            return refer("请补足搬运及前后复核预算")
        return observe("identity")
    if not identity or identity.get("valid") != True or identity.get("match") != "yes":
        return refer("请核实物件身份")
    if perm and not authorized(obs.get("permission")):
        return refer("请核查移动、接触和掉落许可")
    if stage == "start":
        if not texture:
            return observe("surface")
        if not supported(surf):
            return refer("当前材料或力限不足以确认支撑，请更换夹具或补测")
        if not located(pose):
            if not position and credit >= 23:
                return observe("pose")
            return refer("请核查抓取前定位")
        if not mot or mot.get("last") != status or mot.get("held") != False or mot.get("lifted") != False:
            if not state and credit >= 23:
                return observe("motion")
            return refer("请核查初始尝试和持物状态")
        goal = pose["x"] + surf["offset"]
        if goal < 0 or goal > 200:
            return refer("夹持点超出可达范围")
        if not perm:
            return observe("permission")
        if not can_retry(status, surf, goal, station, aim, grip, speed, endpoint):
            return refer("现有观测无法排除途中掉落，请先核查沿途接触条件或增加承托")
        if credit < 21:
            return refer("请补足搬运及复核预算")
        return {"op": "approach", "x": goal}
    if stage == "approach":
        if not perm:
            return observe("permission")
        if credit < 18 or not supported(surf) or not located(pose) or aim == None or abs(aim - pose["x"] - surf["offset"]) >= 0.1:
            return refer("请复核余额、夹持点与力限")
        return {"op": "grasp", "force": surf["max_force"]}
    if stage == "grasp":
        if not touch:
            return observe("contact")
        if not gripping(contact, grip) or not supported(surf) or grip != surf["max_force"]:
            return refer("抓取后接触异常，请协助接持")
        if not perm:
            return observe("permission")
        if credit < 14:
            return refer("请协助接持并补足搬运余额")
        return {"op": "lift"}
    if not state:
        return observe("motion")
    if not mot or mot.get("held") != True or mot.get("lifted") != True:
        return refer("请核查抬起和持物状态")
    if stage == "lift":
        if not perm and not touch and credit >= 12:
            return observe("contact")
        if touch and not gripping(contact, grip):
            return refer("抬起后接触异常，请协助接持")
        if not perm and not texture and credit >= 12:
            return observe("surface")
        if not supported(surf) or grip != surf["max_force"]:
            return refer("抬起后支撑条件异常，请协助接持")
        if not perm and not position and credit >= 12:
            return observe("pose")
        if position and (not located(pose) or aim == None or abs(aim - pose["x"] - surf["offset"]) > 1):
            return refer("请核查抬起时的物件偏移")
        if not perm and not recent_id and credit >= 12:
            return observe("identity")
        if not perm:
            return observe("permission")
        if credit < 10:
            return refer("请协助接持并补足放置及复核余额")
        return {"op": "carry", "x": station, "speed": 1}
    if stage == "carry":
        if not position:
            return observe("pose")
        if not located(pose) or abs(pose["x"] - station) >= 0.1:
            return refer("请校正工位与物件位置")
        if not perm:
            return observe("permission")
        if credit >= 4:
            return {"op": "place"}
    return refer("请上层接管并复核工单")
