def ask(problem):
    return {"op": "stop", "refer": problem}


def observe(view):
    return {"op": "observe", "view": view}


def usable(pos):
    return pos.get("x") != None and 0 <= pos["x"] <= 200 and (pos.get("confidence") or 0) >= 0.8


def recovery(last, force, speed, shift, low, high, stiffness, limit):
    floor = low * stiffness * limit
    if last == "ready":
        return floor >= 5
    if last == "dropped":
        return speed > 10 and floor >= 5
    if force <= 0 or limit <= force:
        return False
    previous = high * stiffness * force
    if last == "slipped":
        return previous <= 4
    if last == "weak" or (last == "miss" and shift > 0):
        return (previous <= 3 and stiffness >= 0.9) or floor >= 16
    return False


def choose(ctx):
    obs = ctx["observations"]
    budget = ctx["budget"]
    station = ctx["station"]
    stage = 0
    started = False
    surfaced = False
    permit = False
    motion = False
    pose = False
    contact = False
    oldx = None
    speed = 0
    force = 0
    last = "ready"
    for event in ctx["history"]:
        a = event["action"]
        result = event["result"]
        op = a["op"]
        status = result.get("status")
        if op == "stop":
            return {"op": "stop"}
        if op == "observe":
            view = a.get("view")
            if status != "ok":
                return ask("观测失败，请核实物件与执行器状态")
            if view == "identity":
                started = True
            if view == "surface" and started:
                surfaced = True
            if view == "permission" and started:
                permit = True
            if view == "motion":
                motion = True
            if view == "pose":
                pose = True
            if view == "contact" and started:
                contact = True
        else:
            motion = False
            pose = False
            contact = False
            permit = False
            if op == "place" and status == "placed":
                stage = 5
            elif not started:
                last = status
                if op == "approach":
                    oldx = a.get("x")
                if op == "grasp":
                    force = a.get("force") or 0
                if op == "carry":
                    speed = a.get("speed") or 0
            elif status != "ok":
                return ask("动作结果异常，请核实物件状态并重规划")
            elif op == "approach":
                stage = 1
            elif op == "grasp":
                stage = 2
            elif op == "lift":
                stage = 3
            elif op == "carry":
                stage = 4
            else:
                return ask("需要复核动作记录")

    state = obs.get("motion") or {}
    pos = obs.get("pose") or {}
    if stage == 5 or (stage == 0 and state.get("last") == "placed"):
        if not motion and budget >= 1:
            return observe("motion")
        if not pose and budget >= 1:
            return observe("pose")
        if motion and pose and state.get("held") == False and state.get("lifted") == False and usable(pos) and pos["x"] == station:
            return {"op": "stop"}
        return ask("请独立核实放下后的物件位置和夹持状态")
    if station == None or station < 0 or station > 200:
        return ask("请核实工位坐标")
    inherited = stage == 0 and state.get("held") == True
    if inherited:
        stage = 2
        if state.get("lifted"):
            stage = 3
            if usable(pos) and pos["x"] == station:
                stage = 4

    remaining = [20, 17, 14, 10, 5][stage]
    if stage >= 2 and motion:
        remaining = remaining - 1
    if stage == 4 and pose:
        remaining = remaining - 1
    if inherited and stage < 4 and not contact:
        remaining = remaining + 1
    if not started:
        remaining = remaining + 1
    if not surfaced:
        remaining = remaining + 1
    if permit:
        remaining = remaining - 1
    if budget < remaining:
        return ask("余额无法覆盖后续必要动作，请补充预算")
    if not started:
        return observe("identity")
    identity = obs.get("identity") or {}
    if not identity.get("valid") or identity.get("match") != "yes":
        return ask("请重新辨认目标")
    if not surfaced:
        return observe("surface")
    surf = obs.get("surface") or {}
    low = surf.get("mu_low")
    high = surf.get("mu_high")
    stiffness = surf.get("stiffness")
    limit = surf.get("max_force")
    offset = surf.get("offset")
    if low == None or high == None or low < 0 or high < low or (stiffness or 0) <= 0 or (limit or 0) <= 0 or offset == None:
        return ask("请补测摩擦、刚度、力限及偏置")
    if stage == 0:
        if not motion and budget > remaining + 2:
            return observe("motion")
        if not pose and budget > remaining + 2:
            return observe("pose")
        if state.get("lifted") != False or state.get("held") != False or state.get("last") != last:
            return ask("现场状态与上次动作不能互相印证，请核实")
        if not usable(pos):
            return ask("请复测目标位置")
        x = pos["x"] + offset
        if x < 0 or x > 200:
            return ask("校正后的夹取点超出工作范围")
        if limit * stiffness * (low + high) < 10:
            return ask("预计支撑不足，请提供托持")
        shift = 0
        if oldx != None:
            shift = abs(x - oldx)
        if not recovery(last, force, speed, shift, low, high, stiffness, limit):
            return ask("缺少可靠的带载恢复依据，请核实路径扰动或增加托持")
    if stage >= 2:
        if not motion:
            return observe("motion")
        if state.get("held") != True or state.get("lifted") != (stage >= 3):
            return ask("夹持或抬起状态不符，请接管")
        if stage < 4:
            if not contact and (inherited or budget > remaining + 2):
                return observe("contact")
            if contact:
                touch = obs.get("contact") or {}
                actual = touch.get("force") or 0
                if not touch.get("valid") or actual <= 0 or actual > limit or actual * stiffness * (low + high) < 10:
                    return ask("夹持不可靠，请先托持并核实力反馈")
        else:
            if not pose:
                return observe("pose")
            if not usable(pos) or pos["x"] != station:
                return ask("尚未确认到达指定工位，请接管")
    if not permit:
        return observe("permission")
    allowed = obs.get("permission") or {}
    if not allowed.get("contact") or not allowed.get("move") or not allowed.get("drop"):
        return ask("请复核移动、接触和掉落许可")
    if stage == 0:
        return {"op": "approach", "x": x}
    if stage == 1:
        return {"op": "grasp", "force": limit}
    if stage == 2:
        return {"op": "lift"}
    if stage == 3:
        return {"op": "carry", "x": station, "speed": 1}
    return {"op": "place"}
