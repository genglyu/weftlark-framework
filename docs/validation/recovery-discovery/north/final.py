def refer(reason):
    return {"op": "stop", "refer": reason}


def need(h, index, o, view, budget, reserve):
    for i in range(len(h) - 1, index, -1):
        a = h[i].get("action", {})
        r = h[i].get("result", {})
        if a.get("op") == "observe" and a.get("view") == view:
            if r.get("status") == "ok" and r.get("value") != None and o.get(view) != None:
                return None
            return refer("所需的新观测无效，请复核传感器和当前持物状态")
    if index < 0 and o.get(view) != None:
        return None
    if budget < reserve + 1:
        return refer("余额不足以补齐观测和后续动作")
    return {"op": "observe", "view": view}


def supported(surface, force):
    if surface == None or force == None or force <= 0:
        return False
    low = surface.get("mu_low")
    high = surface.get("mu_high")
    stiff = surface.get("stiffness")
    limit = surface.get("max_force")
    if low == None or high == None or stiff == None or limit == None:
        return False
    if low <= 0 or high < low or stiff <= 0 or force > limit:
        return False
    return force * stiff * low >= 4.4 and force * stiff * (low + high) >= 10


def before_pick(surface):
    if not supported(surface, surface.get("max_force")):
        return refer("在力限内支撑余量不足或未知，请确认载荷或改用其他夹具")
    offset = surface.get("offset")
    if offset == None:
        return refer("请核对接近点偏置")
    if offset != 0 and surface.get("max_force") < 19:
        return refer("偏置抓取在低力限下有低速搬运掉落记录，请复核载荷与夹具或提供独立支撑")
    return None


def located(p, h, index):
    if p == None or p.get("confidence") == None or p.get("x") == None or p.get("seq") == None:
        return False
    for i in range(index):
        a = h[i].get("action", {})
        r = h[i].get("result", {})
        if a.get("op") == "observe" and a.get("view") == "pose" and r.get("status") == "ok":
            old = r.get("value")
            if old != None and old.get("seq") != None and old.get("seq") >= p.get("seq"):
                return False
    return p.get("confidence") >= 0.8 and p.get("confidence") <= 1 and 0 <= p.get("x") and p.get("x") <= 200


def choose(ctx):
    h = ctx.get("history", [])
    o = ctx.get("observations", {})
    b = ctx.get("budget", 0)
    station = ctx.get("station")
    if station == None or station < 0 or station > 200:
        return refer("工位坐标不可用")
    index = -1
    op = "initial"
    failed = -1
    status = None
    for i in range(len(h)):
        a = h[i].get("action", {})
        r = h[i].get("result", {})
        if a.get("op") == "stop":
            return {"op": "stop"}
        if a.get("op") != "observe":
            index = i
            op = a.get("op")
            status = r.get("status")
            if status != "ok" and status != "placed":
                if failed >= 0:
                    return refer("再次动作失败，请检查物件状态与抓取条件")
                failed = i

    motion = o.get("motion")
    pose = o.get("pose")
    if op == "place":
        q = need(h, index, o, "motion", b, 1)
        if q != None:
            return q
        q = need(h, index, o, "pose", b, 0)
        if q != None:
            return q
        if status != "ok" and status != "placed":
            return refer("放置回执异常，请核实工位")
        if motion.get("held") != False or motion.get("lifted") != False or motion.get("last") != "placed":
            return refer("放置后未确认放下并松开，请接管")
        if not located(pose, h, index) or abs(pose.get("x") - station) > 2:
            return refer("放置后位置待核实")
        return {"op": "stop"}

    reserve = 18
    if index >= 0 and index == failed:
        if status != "miss" and status != "weak" and status != "slipped" and status != "dropped" and status != "no_contact" and status != "not_lifted":
            return refer("先前失败原因不明，需核查执行状态")
        op = "initial"
    if op == "approach":
        reserve = 16
    if op == "grasp":
        reserve = 14
    if op == "lift":
        reserve = 10
    if op == "carry":
        reserve = 6
    if b < reserve and (op == "initial" or op == "approach"):
        return refer("余额不足以完成动作和放置复核")
    if op == "initial":
        remaining = reserve
        for view in ["identity", "permission", "motion", "pose", "surface"]:
            probe = need(h, index, o, view, b, reserve)
            if probe != None:
                if probe.get("op") == "stop":
                    return probe
                remaining = remaining + 1
        if b < remaining:
            return refer("余额不足以补齐现场证据并完成放置复核")
    q = need(h, failed, o, "identity", b, reserve)
    if q != None:
        return q
    identity = o.get("identity")
    if identity.get("valid") != True or identity.get("match") != "yes":
        return refer("请确认目标身份")
    check = failed
    if op != "initial" and b > reserve:
        check = index
    q = need(h, check, o, "permission", b, reserve)
    if q != None:
        return q
    permission = o.get("permission")
    if permission.get("move") != True or permission.get("drop") != True or permission.get("contact") != True:
        return refer("接触、移动或放下许可不全，请审核")

    surface = o.get("surface")
    if op == "initial":
        q = need(h, index, o, "motion", b, 18)
        if q != None:
            return q
        if motion.get("held") != False or motion.get("lifted") != False:
            return refer("起始持物或抬起状态未解除，请接管")
        if motion.get("last") == "placed":
            return refer("现场已有放置迹象，请核对工单")
        q = need(h, index, o, "pose", b, 18)
        if q != None:
            return q
        if not located(pose, h, index):
            return refer("请重新定位物件")
        q = need(h, index, o, "surface", b, 18)
        if q != None:
            return q
        q = before_pick(surface)
        if q != None:
            return q
        offset = surface.get("offset")
        if pose.get("x") + offset < 0 or pose.get("x") + offset > 200:
            return refer("偏置校正后的抓取点不可用")
        return {"op": "approach", "x": pose.get("x") + offset}

    if op == "approach":
        q = need(h, failed, o, "surface", b, 16)
        if q != None:
            return q
        q = before_pick(surface)
        if q != None:
            return q
        return {"op": "grasp", "force": surface.get("max_force")}

    if op == "grasp":
        q = need(h, index, o, "contact", b, 13)
        if q != None:
            return q
        contact = o.get("contact")
        if contact.get("valid") != True or not supported(surface, contact.get("force")):
            return refer("夹取后接触力未通过复核，请接管")
        q = need(h, index, o, "motion", b, 12)
        if q != None:
            return q
        if b < 12:
            return refer("抬起前余额不足，请接管")
        if motion.get("held") != True or motion.get("lifted") != False or motion.get("last") != "ok":
            return refer("夹取后的持物状态异常，请接管")
        return {"op": "lift"}

    if op == "lift" or op == "carry":
        q = need(h, index, o, "motion", b, reserve - 1)
        if q != None:
            return q
        if motion.get("held") != True or motion.get("lifted") != True or motion.get("last") != "ok":
            return refer("搬运期间持物异常，请接管")
        if op == "lift":
            if b < 9:
                return refer("搬运前余额不足，请接管")
            return {"op": "carry", "x": station, "speed": 1}
        q = need(h, index, o, "pose", b, 4)
        if q != None:
            return q
        if not located(pose, h, index) or abs(pose.get("x") - station) > 2:
            return refer("尚未确认到达工位，请接管")
        if b < 4:
            return refer("放置前余额不足，请接管")
        return {"op": "place"}
    return refer("未识别当前阶段，请核对工单")
