def ask(reason):
    return {"op":"stop", "refer":reason}


def look(view):
    return {"op":"observe", "view":view}


def fresh(h, view):
    for i in range(len(h)):
        a = h[len(h) - 1 - i]["action"]
        if a["op"] != "observe":
            break
        if a.get("view") == view:
            return True
    return False


def permitted(p):
    return p and p.get("move") and p.get("contact") and p.get("drop")


def free(m):
    return m and m.get("held") == False and m.get("lifted") == False


def located(p):
    return p and p.get("seq") != None and p.get("confidence") != None and p["confidence"] >= 0.9 and p.get("x") != None and 0 <= p["x"] and p["x"] <= 200


def support(s):
    if not s or s.get("mu_low") == None or s.get("mu_high") == None or s.get("max_force") == None or s.get("stiffness") == None or s.get("offset") == None:
        return False
    if s["mu_low"] <= 0 or s["mu_low"] > s["mu_high"] or s["max_force"] <= 0 or s["stiffness"] <= 0:
        return False
    return s["mu_low"] * s["max_force"] * min(1,s["stiffness"]) >= 4.4


def transfer(s):
    if s["max_force"] >= 19:
        return True
    return s["offset"] == 0 and s["mu_low"] >= 0.64


def contact_ok(c, f):
    if not c or not c.get("valid") or c.get("force") == None or c.get("slip") == None:
        return False
    return 0 < c["force"] and c["force"] <= f and abs(c["force"] - f) <= 0.05 and 0 <= c["slip"] and c["slip"] <= 0.55


def choose(ctx):
    b = ctx["budget"]
    dest = ctx["station"]
    o = ctx["observations"]
    h = ctx["history"]
    m = o.get("motion")
    p = o.get("pose")
    s = o.get("surface")
    c = o.get("contact")
    identity = o.get("identity")
    stage = "start"
    active = False
    reads = 0
    x = None
    if dest == None or dest < 0 or dest > 200:
        return ask("请重新确认目标工位坐标")
    for e in h:
        a = e["action"]
        op = a["op"]
        r = e["result"]
        if op == "observe":
            if r.get("status") != "ok" or not r.get("value"):
                return ask("观测无效，请核查传感器及当前夹持状态")
            active = True
            reads = reads + 1
        else:
            if op == "place" and r.get("status") == "placed":
                stage = "place"
            if active:
                if r.get("status") != "ok" and r.get("status") != "placed":
                    return ask("动作失败，请复核许可、现有支撑及物件位置")
                stage = op
                x = a.get("x")
            reads = 0
    if stage == "place":
        if not fresh(h,"motion") and b >= 2:
            return look("motion")
        if not fresh(h,"pose") and b >= 1:
            return look("pose")
        if fresh(h,"motion") and fresh(h,"pose") and free(m) and m.get("last") == "placed" and located(p) and abs(p["x"] - dest) <= 0.5:
            return {"op":"stop"}
        return ask("放下后未能复核释放和工位位置，请现场确认")
    if stage == "start":
        if b + reads < 22:
            return ask("余额不足以完成搬运和放置复核，请重新分配")
        if not fresh(h,"identity"):
            return look("identity")
        if not identity or not identity.get("valid") or identity.get("match") != "yes":
            return ask("请现场确认物件身份")
        if not fresh(h,"permission"):
            return look("permission")
        if not permitted(o.get("permission")):
            return ask("请审核移动、放下及接触许可")
        if not fresh(h,"surface"):
            return look("surface")
        if not support(s):
            return ask("夹力上限内缺少可靠抬起依据，请核实载荷及夹具")
        if not transfer(s):
            return ask("当前力限和偏心或摩擦条件下有搬运掉落风险，降速分段未充分消除，请核实全程支撑或更换夹具")
        if not fresh(h,"pose") and b > 19:
            return look("pose")
        if not fresh(h,"motion") and b > 19:
            return look("motion")
        if not located(p) or not free(m) or b < 19:
            return ask("请复核位姿、当前持物状态与剩余预算")
        aim = p["x"] + s["offset"]
        if aim < 0 or aim > 200:
            return ask("补偿后抓取点超出行程，请调整工位")
        return {"op":"approach", "x":aim}
    if not permitted(o.get("permission")):
        return ask("许可缺失，请接管并核查当前夹持状态")
    if stage == "approach":
        if not fresh(h,"permission") and b > 17:
            return look("permission")
        if b < 17 or not support(s) or not transfer(s) or not located(p) or x != p["x"] + s["offset"]:
            return ask("夹持位置、承托或预算存疑，请核实")
        return {"op":"grasp", "force":s["max_force"]}
    if stage == "grasp":
        if not fresh(h,"contact"):
            return look("contact")
        if not contact_ok(c,s["max_force"]):
            return ask("夹力或滑移异常，请接管支撑")
        if b > 14 and not fresh(h,"motion"):
            return look("motion")
        if fresh(h,"motion") and (not m or not m.get("held") or m.get("lifted") != False):
            return ask("未能复核夹稳，请接管支撑")
        if b > 14 and not fresh(h,"permission"):
            return look("permission")
        if b < 14:
            return ask("请接管夹持并核对余额")
        return {"op":"lift"}
    if stage == "lift":
        if not fresh(h,"motion"):
            return look("motion")
        if not m or not m.get("held") or not m.get("lifted") or b < 10:
            return ask("无法确认抬起和持续持有，请接管")
        if not fresh(h,"permission"):
            return look("permission")
        if b > 10 and not fresh(h,"contact"):
            return look("contact")
        if fresh(h,"contact") and not contact_ok(c,s["max_force"]):
            return ask("抬起后夹力或滑移异常，请立即辅助承托")
        return {"op":"carry", "x":dest, "speed":1}
    if stage == "carry":
        if not fresh(h,"motion"):
            return look("motion")
        if not fresh(h,"pose"):
            return look("pose")
        if not m or not m.get("held") or not m.get("lifted") or not located(p) or abs(dest - p["x"]) > 0.5:
            return ask("无法确认物件持稳到站，请协助定位及承托")
        if not fresh(h,"permission"):
            return look("permission")
        if b >= 4:
            return {"op":"place"}
        return ask("请协助接管放置及复核")
    return ask("当前阶段未识别，请核实任务状态")
