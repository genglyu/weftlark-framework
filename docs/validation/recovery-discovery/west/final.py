def refer(problem):
    return {"op": "stop", "refer": problem}


def fresh(view, index, history, observations):
    if index < 0:
        return observations.get(view)
    value = None
    for i in range(index + 1, len(history)):
        a = history[i].get("action", {})
        r = history[i].get("result", {})
        if a.get("op") == "observe" and a.get("view") == view:
            value = None
            if r.get("status") == "ok" and r.get("view") == view:
                value = r.get("value")
    return value


def ask(view, index, history, balance, reserve):
    if balance < reserve + 1:
        return refer("余额不足以完成复核和后续动作，请重排工单")
    for i in range(index + 1, len(history)):
        a = history[i].get("action", {})
        if a.get("op") == "observe" and a.get("view") == view:
            return refer("本阶段观测无有效返回，请检查观测通道")
    return {"op": "observe", "view": view}


def reliable(pose, index, history):
    x = pose.get("x")
    c = pose.get("confidence")
    seq = pose.get("seq")
    if x == None or x < 0 or x > 200 or c == None or c < 0.8 or seq == None:
        return False
    for i in range(index):
        a = history[i].get("action", {})
        r = history[i].get("result", {})
        if a.get("op") == "observe" and a.get("view") == "pose":
            p = r.get("value")
            if p != None and p.get("seq") != None and p.get("seq") >= seq:
                return False
    return True


def supported(s, force):
    low = s.get("mu_low")
    high = s.get("mu_high")
    k = s.get("stiffness")
    limit = s.get("max_force")
    if low == None or low <= 0 or high == None or high < low:
        return False
    if k == None or k <= 0 or limit == None or force == None or force <= 0 or force > limit:
        return False
    return low * k * force >= 4.4 and (low + high) * k * force >= 10.4


def carry_evidence(s):
    offset = s.get("offset")
    limit = s.get("max_force")
    low = s.get("mu_low")
    if offset == None or limit == None or low == None:
        return False
    if limit >= 19:
        return True
    return offset == 0 and low * limit >= 11.5


def choose(ctx):
    h = ctx.get("history", [])
    o = ctx.get("observations", {})
    b = ctx.get("budget", 0)
    station = ctx.get("station")
    if station == None or station < 0 or station > 200:
        return refer("请核对工位坐标和可达范围")
    if len(h) >= 64:
        return refer("动作历史过长，请复核当前夹持状态")
    index = -1
    op = "start"
    failed = 0
    status = None
    for i in range(len(h)):
        a = h[i].get("action", {})
        r = h[i].get("result", {})
        if a.get("op") == "stop":
            return {"op": "stop"}
        if a.get("op") != "observe":
            op = a.get("op")
            index = i
            status = r.get("status")
            if status != "ok" and status != "placed":
                failed = failed + 1
        elif r.get("status") != "ok" or r.get("value") == None:
            return refer("观测失败，请检查通道和现场状态")

    motion = fresh("motion", index, h, o)
    pose = fresh("pose", index, h, o)
    if op == "place" or (op == "start" and motion != None and motion.get("last") == "placed"):
        if motion == None:
            return ask("motion", index, h, b, 1)
        if motion.get("held") != False or motion.get("lifted") != False:
            return refer("放置后未证实解除夹持，请接管")
        if pose == None:
            return ask("pose", index, h, b, 0)
        if motion.get("last") != "placed" or not reliable(pose, index, h) or abs(pose.get("x") - station) > 2:
            return refer("放置后的状态或位置存疑，请独立验收")
        return {"op": "stop"}

    if op != "start" and status != "ok":
        if failed > 1:
            return refer("恢复尝试再次失败，请复核接触和物件状态")
        if status != "slipped" and status != "dropped" and status != "weak" and status != "miss" and status != "no_contact":
            return refer("前次动作异常，请检查控制记录和现场")
        op = "start"

    reserve = {"start": 18, "approach": 16, "grasp": 14, "lift": 9, "carry": 6}
    need = reserve.get(op)
    if need == None or b < 0:
        return refer("未知动作阶段或余额异常，请核查记录")
    identity = o.get("identity")
    permission = o.get("permission")
    surface = o.get("surface")
    if op == "start":
        identity = fresh("identity", index, h, o)
        permission = fresh("permission", index, h, o)
        surface = fresh("surface", index, h, o)
        for value in [identity, permission, motion, pose, surface]:
            if value == None:
                need = need + 1
        if b < need:
            return refer("余额不足以复核并完成交付，请重新安排")
    if identity == None:
        return ask("identity", index, h, b, 18)
    if identity.get("valid") != True or identity.get("match") != "yes":
        return refer("无法确认指定物件，请补充身份凭据")
    if permission == None:
        return ask("permission", index, h, b, 18)
    if permission.get("move") != True or permission.get("drop") != True or permission.get("contact") != True:
        return refer("移动、接触或掉落许可不全，请核准作业范围")

    if op == "start":
        if motion == None:
            return ask("motion", index, h, b, 18)
        if motion.get("held") != False or motion.get("lifted") != False or motion.get("last") == "placed":
            return refer("未证实空手且工单待处理，请核对夹具和工位")
        if pose == None:
            return ask("pose", index, h, b, 18)
        if not reliable(pose, index, h):
            return refer("位置不可信，请重新定位物件")
        if surface == None:
            return ask("surface", index, h, b, 18)
        if not supported(surface, surface.get("max_force")):
            return refer("力限下的摩擦与刚度不足或不明，请复核夹具和载荷")
        offset = surface.get("offset")
        if offset == None or pose.get("x") + offset < 0 or pose.get("x") + offset > 200:
            return refer("夹取偏移不明或超出行程，请调整工位")
        if not carry_evidence(surface):
            return refer("缺少该力限、偏移和摩擦条件下的搬运依据，请先复核运输支撑")
        return {"op": "approach", "x": pose.get("x") + offset}

    if surface == None or not supported(surface, surface.get("max_force")):
        return refer("接触条件未知或支撑余量不足，请接管")
    if op != "carry" and not carry_evidence(surface):
        return refer("缺少该力限、偏移和摩擦条件下的搬运依据，请先复核运输支撑")
    if op == "approach":
        if b < 16:
            return refer("夹取后无法支付搬运及复核，请重新安排")
        p = o.get("pose")
        offset = surface.get("offset")
        if p == None or not reliable(p, -1, h) or offset == None or h[index].get("action", {}).get("x") != p.get("x") + offset:
            return refer("接近位置与预计夹取点不符，请重新定位")
        if b > 16 and fresh("permission", index, h, o) == None:
            return ask("permission", index, h, b, 16)
        return {"op": "grasp", "force": surface.get("max_force")}

    if op == "grasp":
        contact = fresh("contact", index, h, o)
        if contact == None:
            return ask("contact", index, h, b, 13)
        if contact.get("valid") != True or not supported(surface, contact.get("force")):
            return refer("实测夹力未证实支撑余量，请接管夹具")
        if motion == None:
            return ask("motion", index, h, b, 12)
        if motion.get("held") != True or motion.get("lifted") != False or motion.get("last") != "ok" or b < 12:
            return refer("夹持状态或抬起预算异常，请接管")
        return {"op": "lift"}

    if motion == None:
        if op == "lift":
            return ask("motion", index, h, b, 9)
        return ask("motion", index, h, b, 5)
    if motion.get("held") != True or motion.get("lifted") != True or motion.get("last") != "ok":
        return refer("未证实抬起且仍持有，请检查现场")
    if op == "lift":
        if b < 9:
            return refer("余额不足以搬运并验收，请接管")
        if b > 9 and fresh("permission", index, h, o) == None:
            return ask("permission", index, h, b, 9)
        return {"op": "carry", "x": station, "speed": 1}
    if pose == None:
        return ask("pose", index, h, b, 4)
    if not reliable(pose, index, h) or abs(pose.get("x") - station) > 2 or b < 4:
        return refer("未证实到站或余额不足，请接管放置")
    if b > 4 and fresh("permission", index, h, o) == None:
        return ask("permission", index, h, b, 4)
    return {"op": "place"}
