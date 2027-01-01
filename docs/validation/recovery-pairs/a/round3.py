def refer(problem):
    return {"op": "stop", "refer": problem}


def observe(view):
    return {"op": "observe", "view": view}


def choose(ctx):
    history = ctx["history"]
    obs = ctx["observations"]
    budget = ctx["budget"]
    station = ctx["station"]
    stage = 0
    started = False
    earlier = False
    fastdrop = False
    checked = False
    prior = {}
    surfaced = False
    motion = False
    pose = False
    contact = False
    permit = False
    for event in history:
        action = event["action"]
        result = event["result"]
        op = action["op"]
        status = result.get("status")
        if op == "stop":
            return {"op": "stop"}
        if op == "observe":
            view = action["view"]
            if status != "ok":
                return refer("观测失败，请核查现场")
            if view == "identity":
                started = True
            if view == "surface":
                if not surfaced:
                    prior = result.get("value") or {}
                surfaced = True
            if view == "motion":
                motion = True
            if view == "contact":
                contact = True
            if view == "pose":
                pose = True
            if view == "permission":
                permit = True
        else:
            motion = False
            pose = False
            contact = False
            permit = False
            if op == "place" and status == "placed":
                stage = 5
            elif started:
                if status != "ok":
                    return refer("动作结果异常，请确认物件状态后重规划")
                if op == "approach":
                    if earlier and not fastdrop and not checked and action["x"] == station:
                        checked = True
                        surfaced = False
                    else:
                        stage = 1
                elif op == "grasp":
                    stage = 2
                elif op == "lift":
                    stage = 3
                elif op == "carry":
                    stage = 4
                else:
                    return refer("需要复核动作记录")
            else:
                earlier = True
                if op == "carry" and status == "dropped" and (action.get("speed") or 0) > 10:
                    fastdrop = True

    state = obs.get("motion") or {}
    pos = obs.get("pose") or {}
    if stage == 5 or (stage == 0 and state.get("last") == "placed"):
        if not motion and budget >= 1:
            return observe("motion")
        if not pose and budget >= 1:
            return observe("pose")
        if state.get("held") == False and state.get("lifted") == False and pos.get("x") == station and (pos.get("confidence") or 0) >= 0.8:
            return {"op": "stop"}
        return refer("需复核放下后的位置和持有状态")
    if stage == 0 and state.get("held"):
        stage = 2
        if state.get("lifted"):
            stage = 3
    remaining = [20, 17, 14, 10, 5][stage]
    checkroute = stage == 0 and earlier and not fastdrop
    if checkroute:
        if not checked:
            remaining = remaining + 6
        else:
            if not motion:
                remaining = remaining + 1
            if not pose:
                remaining = remaining + 1
    if stage >= 2:
        if motion:
            remaining = remaining - 1
        if stage == 4 and pose:
            remaining = remaining - 1
    if permit:
        remaining = remaining - 1
    if not started:
        remaining = remaining + 1
    if not surfaced:
        remaining = remaining + 1
    if budget < remaining:
        return refer("余额不足，请补充完整交付预算")
    if not started:
        return observe("identity")
    identity = obs.get("identity") or {}
    if not identity.get("valid") or identity.get("match") != "yes":
        return refer("目标身份不明，请重新辨认")
    if not surfaced:
        return observe("surface")
    surface = obs.get("surface") or {}
    low = surface.get("mu_low")
    high = surface.get("mu_high")
    stiffness = surface.get("stiffness")
    limit = surface.get("max_force")
    offset = surface.get("offset")
    if low == None or high == None or offset == None or not stiffness or not limit:
        return refer("请补测接触条件与力限")
    if low < 0 or high < low or limit <= 0 or stiffness <= 0:
        return refer("请核实接触参数")
    if limit * stiffness * (low + high) < 10:
        return refer("预测夹持余量不足，请改变支撑方式")
    if stage == 0:
        if checkroute and checked:
            if not motion:
                return observe("motion")
            if not pose:
                return observe("pose")
            if not contact and budget > remaining:
                return observe("contact")
        if not checkroute:
            if not motion and budget > remaining + 2:
                return observe("motion")
            if not pose and budget > remaining + 2:
                return observe("pose")
        if state.get("held") != False or state.get("lifted") != False:
            return refer("起始持有状态不明")
        if pos.get("x") == None or (pos.get("confidence") or 0) < 0.8:
            return refer("请确认目标位置")
        x = pos["x"] + offset
        if x < 0 or x > 200 or station < 0 or station > 200:
            return refer("请确认工作范围")
    if stage >= 2:
        if not motion:
            return observe("motion")
        if state.get("held") != True or state.get("lifted") != (stage >= 3):
            return refer("持有状态异常，请接管")
        if stage == 4:
            if not pose:
                return observe("pose")
            if pos.get("x") != station or (pos.get("confidence") or 0) < 0.8:
                return refer("工位到达未确认，请接管")
    if not permit:
        return observe("permission")
    allowed = obs.get("permission") or {}
    if not allowed.get("move") or not allowed.get("contact") or not allowed.get("drop"):
        return refer("请核实移动、接触和掉落许可")
    if stage == 0:
        if checkroute:
            if not checked:
                return {"op": "approach", "x": station}
            return refer("空载复查无法确认带载路径安全，请先核实沿途扰动或提供托持")
        return {"op": "approach", "x": x}
    if stage == 1:
        return {"op": "grasp", "force": limit}
    if stage == 2:
        return {"op": "lift"}
    if stage == 3:
        return {"op": "carry", "x": station, "speed": 0.1}
    return {"op": "place"}
