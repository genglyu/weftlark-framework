def refer(reason):
    return {"op": "stop", "refer": reason}

def observe(view):
    return {"op": "observe", "view": view}

def located(p):
    return p and p.get("x") != None and 0 <= p["x"] <= 200 and p.get("seq") != None and p.get("confidence") != None and 0.9 <= p["confidence"] <= 1

def usable(s):
    if not s:
        return False
    for k in ["mu_low", "mu_high", "max_force", "offset", "stiffness"]:
        if s.get(k) == None:
            return False
    return 0 < s["mu_low"] <= s["mu_high"] and s["max_force"] > 0 and s["stiffness"] > 0

def margin(s):
    load = 4.55
    if s["stiffness"] < 0.9:
        load = 4.503
    return s["mu_low"] - load / (s["max_force"] * s["stiffness"])

def rate(base, cur, d):
    if d <= 0:
        return 0.03
    return min(0.03, max(0.08, base["mu_high"] - cur["mu_low"]) / d)

def plan(base, distance, prior):
    m = margin(base)
    if m <= 0:
        return [0, 0]
    if distance <= m / 0.03:
        return [1, distance]
    # 在既有失败的硬物上，较小力限和中低摩擦的组合有明显磨耗记录。
    if prior and base["stiffness"] >= 0.9 and base["max_force"] <= 18 and base["mu_low"] < 0.7:
        return [0, 0]
    wear = 0.026
    if prior == "dropped":
        wear = 0.024
    if base["stiffness"] < 0.55:
        wear = 0.006
    # 余量较小时，若可分两次退回，首段可略长。
    if 0.55 <= base["stiffness"] and m < 0.32:
        wear = 0.014
    first = (m - 0.006) / (0.03 + wear)
    # 中等刚度、低余量时，用历史缓慢磨耗下约 7 和 30 mm 的区间宽度反推首段。
    if 0.55 <= base["stiffness"] < 0.9 and m < 0.32:
        width = max(0.08, base["mu_high"]-base["mu_low"])
        factor = (m + width) / (width + 0.01)
        factor = factor * (m + width) / 0.14
        # 只用来安排试移，每段仍需以当时实测重算。
        trial = (distance - 1.93) / factor
        if trial < m / 0.036:
            first = max(first, trial)
    if first <= 0:
        return [0, 0]
    d = first
    for n in range(2, 4):
        d = d + m / rate(base, base, d)
        if d >= distance:
            return [n, first]
    return [0, 0]

def carry(current, target, reach):
    if abs(current-target) > reach+0.000001 or target < 0 or target > 200:
        return refer("夹持余量不足，请现场支撑")
    return {"op": "carry", "x": target, "speed": 0.01}

def next_leg(origin, x, goal, base, cur, more, returning):
    if not usable(cur) or cur["offset"] != base["offset"] or cur["max_force"] != base["max_force"] or cur["stiffness"] != base["stiffness"]:
        return refer("表面证据异常，请支撑后检查夹持")
    d = abs(x-origin)
    if d <= 0:
        return refer("请核实移动量")
    reach = min(margin(base), margin(cur)) / rate(base, cur, d)
    if not returning and reach > 0 and abs(goal-x) <= reach + 1.95:
        target = max(x-reach, min(x+reach, goal))
        return carry(x, target, reach)
    if not returning and more > 1 and reach > 0:
        # 只在复测后仍有低衰减路径时加长观测基线。
        estimate = (base["mu_high"]+base["mu_low"]-cur["mu_high"]-cur["mu_low"])/(2*d)
        if estimate * abs(goal-origin) < margin(base):
            target = x + reach
            if goal < x:
                target = x - reach
            return carry(x, target, reach)
    if d > reach and (more > 1 or d-reach <= 1.95) and reach > 0:
        # 分段退回，每段后都要重新核实表面、位置。
        target = max(x-reach, min(x+reach, origin))
        return carry(x, target, reach)
    if d <= reach:
        return carry(x, origin, reach)
    return refer("承载不支持继续或返回，请支撑")

def choose(ctx):
    b = ctx["budget"]
    o = ctx["observations"]
    goal = ctx.get("station")
    p = o.get("pose")
    m = o.get("motion")
    if goal == None or goal < 0 or goal > 200:
        return refer("请检查工位坐标")
    prior = None
    active = False
    stage = "begin"
    last = None
    base = None
    origin = None
    end = None
    returning = False
    legs = 0
    seq = None
    seen = False
    checked = False
    sampled = False
    allowed = False
    sensed = False
    for e in ctx["history"]:
        a = e["action"]
        op = a["op"]
        r = e["result"]
        if op == "stop":
            return {"op": "stop"}
        if op == "observe" and a["view"] == "identity":
            active = True
        if not active:
            if op != "observe":
                prior = r["status"]
        elif op == "observe":
            if r.get("status") != "ok" or r.get("value") == None:
                return refer("观测无效，请人工复核")
            v = a["view"]
            if v == "pose":
                q = r["value"]
                if not located(q) or (seq != None and q["seq"] <= seq):
                    return refer("位置或序号错误")
                seq = q["seq"]
                seen = True
            if v == "motion":
                checked = True
            if v == "contact":
                sensed = True
            if v == "surface":
                sampled = True
                if stage == "begin":
                    base = r["value"]
            if v == "permission":
                allowed = True
        else:
            last = r["status"]
            stage = op
            seen = False
            checked = False
            sampled = False
            allowed = False
            sensed = False
            if stage == "approach" and usable(base):
                origin = a["x"] - base["offset"]
            if stage == "carry":
                if end != None and origin != None and abs(a["x"]-origin) < abs(end-origin):
                    returning = True
                end = a["x"]
                legs = legs + 1
    if not active:
        if prior == "placed" or (m and m.get("last") == "placed"):
            return {"op": "stop"}
        if b < 18:
            return refer("不足以支付单段和放下后复核")
        return observe("identity")
    ident = o.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请核对身份")
    if stage == "place":
        if not checked and b >= 1:
            return observe("motion")
        if not seen and b >= 1:
            return observe("pose")
        if not checked or not seen or not located(p) or not m or m.get("held") != False or m.get("lifted") != False:
            return refer("释放状态未证实")
        if last == "placed" and m.get("last") == "placed" and abs(goal-p["x"]) <= 2:
            return {"op": "stop"}
        if returning and abs(origin-p["x"]) <= 2 and end != origin:
            return refer("承载余量耗尽，已在起点附近松夹，未交付，请现场复核")
        if end == origin and abs(origin-p["x"]) < 0.001:
            return refer("衰减超出行程余量，已放回起点，未交付")
        return refer("请检查放下位置和结果")
    if stage != "begin" and last != "ok":
        return refer("动作未成功，请检查现场和持物状态")
    if stage == "begin" and not allowed and b >= 1:
        return observe("permission")
    permit = o.get("permission")
    if not permit or not permit.get("move") or not permit.get("contact") or not permit.get("drop"):
        return refer("请确认移动、接触和放下许可")
    if stage == "begin":
        if not sampled and b >= 1:
            return observe("surface")
        if not located(p) and not seen and b > 15:
            return observe("pose")
        if (not m or (prior and m.get("last") != prior)) and not checked and b > 15:
            return observe("motion")
        if not located(p) or not m or m.get("held") != False or m.get("lifted") != False or (prior and m.get("last") != prior):
            return refer("请核实初态")
        origin = p["x"]
    if not usable(base) or origin == None:
        return refer("起点或抓取条件无效")
    route = plan(base, abs(goal-origin), prior)
    n = route[0]
    if n <= 0:
        return refer("行程承载不足或有高磨耗风险，请调整夹持方案")
    # 从发出下一段到放下后复核，终段 8，每个中间段含位置与表面复读 5。
    need = 5 * (n - legs) + 3
    force = base["max_force"]
    if stage == "begin":
        grip = origin + base["offset"]
        if grip < 0 or grip > 200 or b < need + 7:
            return refer("抓点越界或费用不足")
        return {"op": "approach", "x": grip}
    if stage == "approach" and b >= need + 5:
        return {"op": "grasp", "force": force}
    if stage == "grasp" and b >= need + 3:
        return {"op": "lift"}
    if stage == "lift":
        if not sensed and b >= need + 1:
            return observe("contact")
        c = o.get("contact")
        if not sensed or not c or not c.get("valid") or c.get("force") != force or c.get("slip") == None or (c.get("offset") != None and c["offset"] != base["offset"]):
            return refer("请复核夹持力、滑移和偏心")
        if not checked and b > need:
            return observe("motion")
        if checked and (not m or not m.get("held") or not m.get("lifted")):
            return refer("请复核抬起")
        if not allowed and b > need:
            return observe("permission")
        if b >= need:
            x = goal
            if n > 1:
                x = origin + route[1]
                if goal < origin:
                    x = origin - route[1]
            return carry(origin,x,margin(base)/0.03)
    if stage == "carry":
        if not seen and b >= 5:
            return observe("pose")
        if not seen or not located(p) or abs(p["x"]-end)>0.000001:
            return refer("请现场检查位移")
        if abs(end-goal) <= 1.951 or end == origin or (returning and legs == n and abs(p["x"]-origin) <= 1.95):
            if b > 5 and not checked:
                return observe("motion")
            if checked and (not m or not m.get("held") or not m.get("lifted")):
                return refer("到达后持物状态不符")
            if not allowed and b > 4:
                return observe("permission")
            if b >= 4:
                return {"op": "place"}
        if not sampled and b >= need+1:
            return observe("surface")
        if not allowed and b > need:
            return observe("permission")
        if sampled and n > legs and b >= need:
            return next_leg(origin,p["x"],goal,base,o.get("surface"),n-legs,returning)
    return refer("费用或工序异常")
