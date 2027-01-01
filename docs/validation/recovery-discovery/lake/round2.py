def ask(reason):
    return {"op":"stop","refer":reason}


def look(view):
    return {"op":"observe","view":view}


def permitted(p):
    return p and p.get("move") and p.get("contact") and p.get("drop")


def clear(m):
    return m and m.get("held") == False and m.get("lifted") == False


def localized(p):
    return p and p.get("confidence") != None and p.get("confidence") >= 0.9 and p.get("x") != None and 0 <= p["x"] and p["x"] <= 200


def support(s):
    if not s or s.get("mu_low") == None or s.get("max_force") == None or s.get("stiffness") == None or s.get("offset") == None:
        return False
    if s["mu_low"] <= 0 or s["max_force"] <= 0 or s["stiffness"] <= 0:
        return False
    return s["mu_low"] * s["max_force"] * min(1,s["stiffness"]) >= 4.4


def seen(h, view):
    for i in range(len(h)):
        a = h[len(h) - 1 - i]["action"]
        if a["op"] != "observe":
            break
        if a.get("view") == view:
            return True
    return False


def advance(x,dest,b):
    n = 1
    for i in range(3):
        if abs(x - dest) > n * 20 and b >= 9 + 3 * n:
            n = n + 1
    if n == 1:
        return {"op":"carry","x":dest,"speed":0.1}
    return {"op":"carry","x":x + (dest - x) / n,"speed":0.1}


def choose(ctx):
    b = ctx["budget"]
    dest = ctx["station"]
    o = ctx["observations"]
    h = ctx["history"]
    m = o.get("motion")
    p = o.get("pose")
    s = o.get("surface")
    c = o.get("contact")
    stage = "start"
    status = ""
    active = False
    reads = 0
    x = 0
    f = 0
    for e in h:
        a = e["action"]
        op = a["op"]
        if op == "observe":
            if e["result"].get("status") != "ok" or not e["result"].get("value"):
                return ask("观测缺失，请核实当前状态")
            active = True
            reads = reads + 1
        else:
            if op == "place" and e["result"].get("status") == "placed":
                stage = "place"
            if active:
                stage = op
                status = e["result"].get("status")
                x = a.get("x")
                f = a.get("force")
            reads = 0
    if stage == "place":
        if not seen(h,"motion") and b >= 2:
            return look("motion")
        if not seen(h,"pose") and b >= 1:
            return look("pose")
        if seen(h,"motion") and seen(h,"pose") and clear(m) and m.get("last") == "placed" and localized(p) and abs(p["x"] - dest) <= 0.5:
            return {"op":"stop"}
        return ask("放置后未能独立确认释放及工位位置，请检查")
    if status and status != "ok":
        return ask("动作未完成，请复核当前位姿、夹持和许可")
    if dest < 0 or dest > 200 or b < 1:
        return ask("目标越界或余额耗尽")
    if stage == "start":
        if b + reads < 21:
            return ask("余额不足以覆盖完整搬运和放下复核，请重新分配")
        if not seen(h,"identity"):
            return look("identity")
        identity = o.get("identity")
        if not identity or not identity.get("valid") or identity.get("match") != "yes":
            return ask("请现场确认目标身份")
        if not seen(h,"permission"):
            return look("permission")
        if not permitted(o.get("permission")):
            return ask("请核实移动、接触和放下许可")
        if not seen(h,"surface"):
            return look("surface")
        if not support(s):
            return ask("摩擦和刚度下界对应的夹持支撑不足，请核对载荷和夹具")
        if not localized(p) or not clear(m):
            return ask("初始位姿或夹持状态不明，请先确认")
        aim = p["x"] + s["offset"]
        if aim < 0 or aim > 200:
            return ask("补偿后目标超出行程，请调整工位")
        return {"op":"approach","x":aim}
    if not permitted(o.get("permission")):
        return ask("许可缺失，请接管并核查夹持状态")
    if stage == "approach":
        if b < 16 or not support(s):
            return ask("预算或支撑余量不足，请核实")
        return {"op":"grasp","force":s["max_force"]}
    if stage == "grasp":
        if not seen(h,"contact"):
            return look("contact")
        if not c or not c.get("valid") or c.get("force") == None or c["force"] <= 0 or c["force"] > s["max_force"]:
            return ask("夹力反馈异常，请接管支撑")
        if b < 13 or abs(c["force"] - f) > 0.05 or c.get("slip") == None or c["slip"] > 0.55:
            return ask("夹持不稳或余额不足，请接管")
        return {"op":"lift"}
    if stage == "lift":
        if not seen(h,"motion"):
            return look("motion")
        if not m or not m.get("held") or not m.get("lifted") or b < 9:
            return ask("未确认抬起和持续持有，请接管")
        if not seen(h,"permission"):
            return look("permission")
        return advance(p["x"],dest,b)
    if stage == "carry":
        if x != dest:
            if b < 9:
                return ask("无法确认后续搬运预算，请接管")
            return advance(x,dest,b)
        if not seen(h,"pose"):
            return look("pose")
        if not localized(p) or abs(x - p["x"]) > 0.5:
            return ask("搬运位置不符，请接管并重新定位")
        if not seen(h,"motion"):
            return look("motion")
        if m and m.get("held") and m.get("lifted") and b >= 4:
            return {"op":"place"}
        return ask("无法确认持物到站，请接管")
    return ask("当前阶段未识别，请重建现场状态")
