def observe(view):
    return {"op": "observe", "view": view}

def refer(problem):
    return {"op": "stop", "refer": problem}

def located(p):
    return p and p.get("x") != None and p["x"] >= 0 and p["x"] <= 200 and p.get("confidence") and p["confidence"] >= 0.9 and p.get("seq") != None

def usable(s):
    return s and s.get("offset") != None and s.get("max_force") and s["max_force"] > 0 and s.get("stiffness") and s["stiffness"] > 0 and s.get("mu_low") != None and s["mu_low"] >= 0 and s.get("mu_high") != None and s["mu_high"] >= s["mu_low"]

def margin(surface):
    return surface["mu_low"] - 4.6 / (surface["max_force"] * surface["stiffness"])

def span(surface):
    return max(0.08, surface["mu_high"] - surface["mu_low"])

def intermediate(ds, length, m, width):
    # 假设两次区间没有可见变化，但读数量化可能掩盖约 0.01 的变化。
    # 提前给下次复测后退回留量。只用于安排中间点。
    from_local = (m - 0.005) / (0.03 + 0.01 / ds)
    from_span = ds * (m - width - 0.01) / 0.02
    growth = 1 + m / width
    want = max(ds * 2, 1.08 * length / growth)
    return min(ds * growth, max(from_local, from_span), want)

def route(length, base):
    # 这里规划区间稳定时的可达距离与费用，每次发令另算承载。
    m = margin(base)
    width = span(base)
    if m <= 0:
        return [0, 0]
    if length <= m / 0.035:
        return [1, m / 0.035]
    # 公开练习中有明显衰减的偏心样本，有效夹力均不超过 18。
    if m <= 0.005 or (base["offset"] != 0 and base["max_force"] * base["stiffness"] <= 18):
        return [0, 0]
    # 试移按每毫米损失 0.025、退回 0.03、读数半格 0.005 预留。
    first = (m - 0.005) / 0.055
    best = [0, 0]
    for step in [min(m / 0.07, first), first]:
        ds = step
        for count in range(2, 7):
            if length <= ds * (1 + m / width):
                if best[0] == 0 or best[0] > count:
                    best = [count, step]
            ds = intermediate(ds, length, m, width)
    return best

def move(current, target, distance):
    if distance <= 0:
        return refer("需补充承载依据")
    x = target
    if abs(target - current) > distance:
        x = current + max(-distance, min(distance, target - current))
    return {"op": "carry", "x": x, "speed": 1}

def continue_trip(origin, x, goal, base, s, remaining):
    if not usable(s) or s["offset"] != base["offset"] or s["max_force"] != base["max_force"]:
        return refer("夹持参数异常，请接管")
    ds = abs(x - origin)
    if ds <= 0:
        return refer("未确认前进距离")
    slope = max(span(base), base["mu_high"] - s["mu_low"]) / ds
    rate = min(0.035, slope)
    reach = min(margin(s), margin(base)) / rate
    if abs(goal - x) <= reach:
        return move(x, goal, reach)
    # 变差后退回也要重算，只有回到原支撑点或到工位才能松夹。
    stable = s["mu_low"] >= base["mu_low"] and s["mu_high"] >= base["mu_high"] and s["stiffness"] >= base["stiffness"]
    if remaining > 1 and stable:
        next_point = intermediate(ds, abs(goal - origin), margin(base), span(base))
        if next_point > ds:
            return move(x, goal, min(reach, next_point - ds))
    back = min(margin(s), margin(base)) / min(0.03, slope)
    if ds <= back:
        return move(x, origin, back)
    return refer("余程与退回都缺少承载依据，请接管")

def choose(ctx):
    b = ctx["budget"]
    goal = ctx["station"]
    obs = ctx["observations"]
    pose = obs.get("pose")
    motion = obs.get("motion")
    touch = obs.get("contact")
    active = False
    phase = "start"
    last = None
    legs = 0
    end = None
    origin = None
    base = None
    allowed = False
    sampled = False
    seen = False
    checked = False
    sensed = False
    for event in ctx["history"]:
        a = event["action"]
        r = event["result"]
        op = a["op"]
        if op == "stop":
            return {"op": "stop"}
        if op == "observe":
            v = a["view"]
            if r["status"] != "ok":
                return refer("观测不可用")
            if v == "identity":
                active = True
            if v == "permission":
                allowed = True
            if v == "pose":
                seen = True
            if v == "motion":
                checked = True
            if v == "surface":
                sampled = True
                if phase == "start" and active:
                    base = r.get("value")
            if v == "contact":
                sensed = True
        else:
            allowed = False
            sampled = False
            seen = False
            checked = False
            sensed = False
            last = r["status"]
            if active or op == "place":
                phase = op
            if active and op == "approach" and usable(base):
                origin = min(200, max(0, a["x"] - base["offset"]))
            if active and op == "carry":
                legs = legs + 1
                end = a["x"]
    if phase == "place":
        if b >= 1 and not checked:
            return observe("motion")
        if b >= 1 and not seen:
            return observe("pose")
        if not checked or not motion or motion.get("held") != False or motion.get("lifted") != False:
            return refer("请核实是否已松夹")
        if last == "placed" and located(pose) and pose["x"] == goal and (seen or end == goal):
            return {"op": "stop"}
        if last == "misplaced" and end != None and end == origin:
            return refer("试移后承载证据不足，已退回松夹，请更换夹持方案")
        return refer("请复核释放位置")
    if phase != "start" and last != "ok":
        return refer("请复核动作失败后的现场")
    if not active:
        if motion and motion.get("last") == "placed" and motion.get("held") == False and motion.get("lifted") == False:
            return refer("已有放下状态，请核实现场及工单归属")
        if goal == None or goal < 0 or goal > 200:
            return refer("请核对工位坐标")
        if b < 18:
            return refer("余额不足以完成搬运和复核")
        return observe("identity")
    ident = obs.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请现场确认身份")
    if not allowed and phase == "start" and b >= 1:
        return observe("permission")
    permit = obs.get("permission")
    if not permit or not permit.get("contact") or not permit.get("move") or not permit.get("drop"):
        return refer("请确认接触、移动和放下许可")
    if phase == "start" and not sampled and b >= 1:
        return observe("surface")
    if not usable(base):
        return refer("请测量摩擦、刚度、偏心和力限")
    force = base["max_force"]
    if phase == "start":
        if not located(pose) and not seen and b > 15:
            return observe("pose")
        if (not motion or (last and motion.get("last") != last)) and not checked and b > 15:
            return observe("motion")
        if not located(pose) or not motion or motion.get("held") != False or motion.get("lifted") != False or (last and motion.get("last") != last):
            return refer("请核实起点支撑和夹具初态")
        origin = pose["x"]
    if origin == None:
        return refer("缺起点")
    length = abs(goal - origin)
    plan = route(length, base)
    count = plan[0]
    if count == 0:
        return refer("无法保证承载或偏心夹持，请换夹具")
    # 从首个 carry 前至松夹确认，末段耗 7，每个中间段耗 5。
    reserve = 2 + 5 * (count - legs)
    if phase == "start":
        if b < reserve + 8:
            return refer("余额不足以分段搬运并复核")
        x = origin + base["offset"]
        if x < 0 or x > 200:
            return refer("抓点超限")
        return {"op": "approach", "x": x}
    if phase == "approach" and b >= reserve + 6:
        if not allowed and b > reserve + 7:
            return observe("permission")
        if not seen and b > reserve + 7:
            return observe("pose")
        if seen and (not located(pose) or abs(pose["x"] - origin) > 0.001):
            return refer("请复核接近后的目标位置")
        return {"op": "grasp", "force": force}
    if phase == "grasp":
        if not sensed and b >= reserve + 4:
            return observe("contact")
        if not sensed or not touch or not touch.get("valid") or touch.get("force") != force:
            return refer("请复核夹持")
        if b >= reserve + 3:
            return {"op": "lift"}
    if phase == "lift":
        if not checked and b >= reserve + 1:
            return observe("motion")
        if not checked or not motion or not motion.get("held") or not motion.get("lifted"):
            return refer("请复核夹持和抬起状态")
        if not allowed and b > reserve:
            return observe("permission")
        if b >= reserve:
            return move(origin, goal, plan[1])
    if phase == "carry" and end != goal and end != origin:
        if not seen and b >= reserve + 2:
            return observe("pose")
        if not sampled and b >= reserve + 1:
            return observe("surface")
        if not seen or not located(pose) or abs(pose["x"] - end) > 0.001 or not sampled:
            return refer("请检查试移位置和表面")
        if not allowed and b > reserve:
            return observe("permission")
        if b >= reserve and count > legs:
            return continue_trip(origin, pose["x"], goal, base, obs.get("surface"), count - legs)
    if phase == "carry" and (end == goal or end == origin):
        if not allowed and b >= 5:
            return observe("permission")
        if not checked and b >= 5:
            return observe("motion")
        if checked and (not motion or not motion.get("held") or not motion.get("lifted")):
            return refer("请核实到达后的夹持")
        if not seen and b >= 4:
            return observe("pose")
        if not seen or not located(pose) or abs(pose["x"] - end) > 0.001:
            return refer("请检查工位或退回点")
        if b >= 3:
            return {"op": "place"}
    return refer("现场或预算与预期不符")
