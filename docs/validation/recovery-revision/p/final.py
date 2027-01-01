def ask(view):
    return {"op": "observe", "view": view}

def refer(reason):
    return {"op": "stop", "refer": reason}

def fresh(history, start, view):
    for j in range(start, len(history)):
        event = history[j]
        if event["action"].get("view") == view:
            r = event["result"]
            return r["status"] == "ok" and r.get("value") != None
    return False

def located(p):
    return p and p.get("x") != None and 0 <= p["x"] <= 200 and p.get("confidence") != None and p["confidence"] >= 0.9 and p.get("seq") != None

def usable(s):
    if not s:
        return False
    for key in ["mu_low", "mu_high", "stiffness", "max_force", "offset"]:
        if s.get(key) == None:
            return False
    return s["mu_low"] > 0 and s["mu_high"] > s["mu_low"] and s["stiffness"] > 0 and s["max_force"] > 0

def permitted(p):
    return p and p.get("move") and p.get("contact") and p.get("drop")

def legs(distance, step, ratio):
    reach = 0
    for number in range(1, 4):
        reach = reach + step
        if distance <= reach:
            return number
        step = step * ratio
    return 0

def choose(ctx):
    h = ctx["history"]
    o = ctx["observations"]
    b = ctx["budget"]
    station = ctx.get("station")
    p = o.get("pose")
    m = o.get("motion")
    if station == None or station < 0 or station > 200:
        return refer("请核实工位坐标")

    # 以首次主动核实身份为界，先前的失败只描述接手时的现场。
    stage = "begin"
    active = False
    i = 0
    n = 0
    dest = None
    step = 0
    surface = None
    prior = None
    seq = None
    for j in range(len(h)):
        a = h[j]["action"]
        r = h[j]["result"]
        op = a["op"]
        if op == "observe":
            if a["view"] == "identity":
                active = True
            if active:
                if r["status"] != "ok" or r.get("value") == None:
                    return refer("观测无效，请核实现场和夹持")
                if a["view"] == "pose":
                    q = r["value"]
                    if not located(q) or (seq != None and q["seq"] <= seq):
                        return refer("请核查位置采样时效")
                    seq = q["seq"]
                if a["view"] == "surface":
                    if not usable(r["value"]):
                        return refer("请检查摩擦区间、刚度、抓点与力限")
                    if surface == None:
                        surface = r["value"]
                    elif r["value"] != surface:
                        return refer("表面条件变化，请外部支撑后再处置")
        else:
            i = j + 1
            if not active:
                prior = r["status"]
            else:
                stage = op
                if r["status"] != "ok" and r["status"] != "placed":
                    return refer("请核实执行结果及持物状态")
                if op == "approach":
                    if not usable(surface):
                        return refer("抓取参数缺失")
                    dest = a["x"] - surface["offset"]
                if op == "carry":
                    if dest == None:
                        return refer("请复核搬运起点及支撑")
                    n = n + 1
                    step = abs(a["x"] - dest)
                    dest = a["x"]

    if stage == "begin" and (prior == "placed" or (m and m.get("last") == "placed")):
        stage = "place"
    if not active:
        if stage == "begin" and b < 18:
            return refer("余额不足以完成带观测的单段交付")
        if b >= 1:
            return ask("identity")
        return refer("无法核实身份")
    ident = o.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请确认目标物身份")

    if stage == "place":
        if not fresh(h, i, "motion"):
            if b >= 1:
                return ask("motion")
            return refer("放下后缺少松夹证据，请独立复核")
        if not m or m.get("held") != False or m.get("lifted") != False or m.get("last") != "placed":
            return refer("请检查是否已正确松夹")
        if not fresh(h, i, "pose") and b >= 1:
            return ask("pose")
        if located(p) and p["x"] == station and (fresh(h, i, "pose") or dest == station):
            return {"op": "stop"}
        return refer("请核实放下位置")

    if b < 1:
        return refer("余额耗尽，请外部复核现场")
    if stage == "begin" and not fresh(h, i, "permission"):
        return ask("permission")
    if not permitted(o.get("permission")):
        return refer("需要接触、移动及放下许可")
    if stage == "begin" and not fresh(h, i, "surface"):
        return ask("surface")
    if not usable(surface) or not located(p):
        return refer("请核实物体位置与表面参数")
    x = p["x"]
    f = surface["max_force"]
    # 由 1 mm/s 的公开反馈估计承载下限和首段摩擦变化率，另留余量。
    load = 4.58
    margin = surface["mu_low"] - load / (f * surface["stiffness"])
    width = surface["mu_high"] - surface["mu_low"]
    ratio = margin / width
    limit = margin / 0.03
    if margin <= 0:
        return refer("承载余量不足，请更换夹具")

    if stage == "carry":
        if not fresh(h, i, "pose"):
            if b >= 3:
                return ask("pose")
            return refer("请支撑并核实搬运终点")
        if abs(x - dest) > 0.000001:
            return refer("位移异常，请外部支撑")
        if x == station:
            if b >= 4 and not fresh(h, i, "permission"):
                return ask("permission")
            if b >= 2:
                return {"op": "place"}
            return refer("需辅助放下")
        if not fresh(h, i, "surface"):
            if b >= 7:
                return ask("surface")
            return refer("需辅助承载并重新测量表面")
        # 两次区间相同，按最近一段位移估计与两读数相容的衰减率。
        limit = max(limit, step * ratio)

    distance = abs(station - x)
    count = legs(distance, limit, ratio)
    if count == 0 or n + count > 3:
        return refer("按观测区间无法覆盖后续路程，请改用外部支撑")
    if stage == "begin":
        if not m or m.get("held") != False or m.get("lifted") != False:
            return refer("请核实初始夹持和支撑状态")
        grip = x + surface["offset"]
        if grip < 0 or grip > 200:
            return refer("抓点越界，请调整工装")
        if count > 1 and (limit < 6 or (surface["offset"] != 0 and f < 4 * load)):
            return refer("试移余量或偏心抓取力限偏低，请先提供支撑或独立磨耗估计")
        # 前三次读取已付费。余下固定费用 10，每段动作及复测另需 5。
        if b < 10 + 5 * count:
            return refer("余额不足以完成整条路径")
        return {"op": "approach", "x": grip}
    if stage == "approach":
        if b < 8 + 5 * count:
            return refer("夹取前复算余额不足")
        if b >= 12 + 5 * count and not fresh(h, i, "permission"):
            return ask("permission")
        return {"op": "grasp", "force": f}
    if stage == "grasp":
        if b >= 9 + 5 * count and not fresh(h, i, "permission"):
            return ask("permission")
        if not fresh(h, i, "contact"):
            return ask("contact")
        c = o.get("contact")
        if not c or not c.get("valid") or c.get("force") != f or c.get("slip") == None:
            return refer("请实测夹持力及滑移")
        if c.get("offset") != None and c["offset"] != surface["offset"]:
            return refer("请检查抓点偏差")
        if b < 5 + 5 * count:
            return refer("抬起前余额不足，请辅助承载")
        return {"op": "lift"}
    if stage == "lift":
        for v in ["permission", "motion"]:
            if not fresh(h, i, v):
                return ask(v)
        if not m or not m.get("held") or not m.get("lifted"):
            return refer("请核实抬起及持物状态")
    if stage == "lift" or stage == "carry":
        if b >= 3 + 5 * count and not fresh(h, i, "permission"):
            return ask("permission")
        if b < 1 + 5 * count:
            return refer("请支撑后辅助放下")
        target = station
        if count > 1:
            if n > 0 and ratio >= 1:
                limit = min(limit, distance * 0.55)
            if station < x:
                limit = -limit
            target = x + limit
        return {"op": "carry", "x": target, "speed": 1}
    return refer("请核对当前工步")
