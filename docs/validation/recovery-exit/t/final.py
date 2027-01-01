def ask(view):
    return {"op":"observe","view":view}

def refer(reason):
    return {"op":"stop","refer":reason}

def located(p):
    return p and p.get("x") != None and 0 <= p["x"] <= 200 and p.get("seq") != None and p.get("confidence") != None and 0.9 <= p["confidence"] <= 1

def usable(s):
    if not s:
        return False
    for key in ["mu_low","mu_high","stiffness","max_force","offset"]:
        if s.get(key) == None:
            return False
    return s["mu_high"] >= s["mu_low"] >= 0 and s["max_force"] > 0 and s["stiffness"] > 0

def margin(s):
    return s["mu_low"] - 4.505 / (s["stiffness"] * s["max_force"])

def route(s,length,prior):
    m = margin(s)
    if m <= 0 or length <= 0:
        return [0,0]
    if length <= m / 0.03 + 1.98:
        return [1,min(m / 0.03,length)]
    w = max(0.08,s["mu_high"]-s["mu_low"])
    # 公开记录中，刚性、低力限且夹取或抬起已失败的物件可能严重磨耗。
    if s["stiffness"] >= 1 and s["max_force"] <= 18 and s["mu_low"] < 0.70 and (prior == "miss" or prior == "slipped"):
        return [0,0]
    # 为试移后返回起点留量。弱夹且低刚度的练习中磨耗较小。
    wear = 0.021
    if s["stiffness"] < 0.6 and prior == "weak":
        wear = 0.008
    first = (m - 0.005) / (0.03 + wear)
    if first <= 0:
        return [0,0]
    ratio = 1 + m / w
    if length <= first * ratio:
        return [2,first]
    if length <= first * ratio * ratio:
        # 预计每毫米下降 0.002 时，若常规首段不足以用三段抵达，
        # 延至两次分段回退的试移上限。
        loss = 0.002 * first
        dest = first * (1 + (m-loss)/(w+loss))
        if dest * (1+(m-0.002*dest)/(w+0.002*dest)) < length and wear > 0.01:
            # 试移损失率按 0.02。两次回撤各按 0.03 算可走距离。
            # 连续模型对应 0.02 + 0.03² / (2 × 0.03 − 0.02) = 0.0425。
            # 练习按量化读数微调，回撤时仍须重新验算实测区间。
            first = m / 0.0423
        return [3,first]
    return [0,0]

def advance(x,goal,reach,s,rate):
    if reach <= 0:
        return refer("承载不足，请辅助支撑")
    dest = goal
    if abs(goal-x) > reach:
        dest = x + min(reach,max(-reach,goal-x))
    # 用计划落点复算当前承载，速度按余量分档。
    scale = s["max_force"] * s["stiffness"]
    floor = (s["mu_low"] - abs(dest-x)*rate) * scale
    if floor < 4.50499 or dest < 0 or dest > 200:
        return refer("拟发动作缺少承载依据或超出行程")
    speed = 0.05
    if floor >= 4.51:
        speed = 0.1
    if floor >= 4.58:
        speed = 1
    return {"op":"carry","x":dest,"speed":speed}

def next_leg(base,s,origin,x,goal,remaining,returning):
    if not usable(s) or s["offset"] != base["offset"] or s["max_force"] != base["max_force"] or s["stiffness"] != base["stiffness"]:
        return refer("夹持工况已变化，请辅助支撑并核实")
    ds = abs(x-origin)
    if ds <= 0:
        return refer("试移距离不明，请支撑后复核")
    m = min(margin(s),margin(base))
    w = max(0.08,base["mu_high"] - base["mu_low"])
    loss = max(0,base["mu_low"]-s["mu_low"])
    rate = min(0.03,(w+loss)/ds)
    reach = m / rate
    if returning:
        if ds <= reach:
            return advance(x,origin,reach,s,rate)
        return refer("退回余量不足，请接管")
    if abs(x-goal) <= reach + 1.98:
        return advance(x,goal,reach,s,rate)
    if remaining >= 2 and loss <= 0.005+0.005*ds:
        # 复测一次后仍需在承载区间内能退回，允许观测有半格舍入。
        limit = ds * (margin(base) - w - 0.01) / (2 * (loss + 0.005))
        step = min(limit - ds,reach)
        # 若按测得的慢磨耗还能到达，缩短中间段，为使用 1 mm/s 留量。
        extra = 0.085 / (s["max_force"]*s["stiffness"])
        shorter = min(step,(m-extra)/rate)
        future_loss = 0
        if loss > 0:
            future_loss = (loss+0.005)*(1+shorter/ds)+0.005
        forecast = (ds+shorter)*(1+(margin(base)-future_loss-extra)/(w+future_loss))
        if shorter > 0 and forecast >= abs(goal-origin):
            step = shorter
        if step > 0 and (ds+step)*(1+m/(w+loss)) + 1.98 >= abs(origin-goal):
            return advance(x,goal,step,s,rate)
    if ds <= reach or remaining >= 2:
        return advance(x,origin,reach,s,rate)
    return refer("无法覆盖余程或退回，请支撑并接管")

def choose(ctx):
    o = ctx["observations"]
    b = ctx["budget"]
    p = o.get("pose")
    c = o.get("contact")
    motion = o.get("motion")
    goal = ctx.get("station")
    if goal == None or goal < 0 or goal > 200:
        return refer("请核实工位坐标")
    active = False
    stage = "start"
    origin = None
    dest = None
    base = None
    prior = None
    last = None
    allowed = False
    seen = False
    checked = False
    sensed = False
    sampled = False
    legs = 0
    returning = False
    seq = None
    for event in ctx["history"]:
        a = event["action"]
        r = event["result"]
        op = a["op"]
        if op == "stop":
            return {"op":"stop"}
        if op == "observe":
            v = a["view"]
            if v == "identity":
                active = True
            if active:
                if r.get("status") != "ok" or r.get("value") == None:
                    return refer("观测失败，请现场复核")
                if v == "permission":
                    allowed = True
                if v == "pose":
                    q = r["value"]
                    if not located(q) or (seq != None and q["seq"] <= seq):
                        return refer("请核实位置和采样时序")
                    seq = q["seq"]
                    seen = True
                if v == "motion":
                    checked = True
                if v == "contact":
                    sensed = True
                if v == "surface":
                    sampled = True
                    if stage == "start":
                        base = r["value"]
        else:
            if active:
                stage = op
                last = r.get("status")
                allowed = False
                seen = False
                checked = False
                sensed = False
                sampled = False
                if stage == "approach" and usable(base):
                    origin = a["x"] - base["offset"]
                if stage == "carry":
                    if dest != None and origin != None and abs(a["x"]-origin) < abs(dest-origin):
                        returning = True
                    dest = a["x"]
                    legs = legs + 1
            else:
                prior = r.get("status")
    if not active:
        if prior == "placed" or (motion and motion.get("last") == "placed"):
            return {"op":"stop"}
        if b < 18:
            return refer("余额不足以完成单段交付和验收")
        return ask("identity")
    ident = o.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请确认目标身份")
    if stage == "place":
        if b >= 1 and not checked:
            return ask("motion")
        if b >= 1 and not seen:
            return ask("pose")
        if not checked or not motion or motion.get("held") != False or motion.get("lifted") != False or not seen or not located(p):
            return refer("请复核松夹状态与最终位置")
        if last == "placed" and motion.get("last") == "placed" and abs(p["x"]-goal) <= 2:
            return {"op":"stop"}
        if dest == origin and abs(p["x"]-origin) <= 0.001:
            return refer("承载不足，已退回起点松夹，未完成交付，请更换夹持方案")
        return refer("放下后验收未通过，请复核")
    if stage != "start" and last != "ok":
        return refer("执行失败，请检查现场")
    if stage == "start" and not allowed and b >= 1:
        return ask("permission")
    permit = o.get("permission")
    if not permit or not permit.get("move") or not permit.get("drop") or not permit.get("contact"):
        return refer("需核实接触、移动与放下许可")
    if stage == "start" and not sampled and b >= 1:
        return ask("surface")
    if not usable(base):
        return refer("请复核摩擦、刚度、偏心与力限")
    if stage == "start":
        if not located(p) and not seen and b >= 16:
            return ask("pose")
        if not checked and b >= 16 and (not motion or (prior and motion.get("last") != prior)):
            return ask("motion")
        if not located(p) or not motion or motion.get("held") != False or motion.get("lifted") != False or (prior and motion.get("last") != prior):
            return refer("请复核起点与初始支撑")
        origin = p["x"]
    if origin == None:
        return refer("缺少起点")
    dist = abs(goal-origin)
    plan = route(base,dist,prior)
    count = plan[0]
    if count == 0:
        return refer("磨耗风险或承载余量不足，请改用辅助支撑")
    # 每个中间段 5，末段 8 含放下前位置及放下后两份观测。
    reserve = 3+5*(count-legs)
    if stage == "start":
        if b < reserve+7:
            return refer("余额不足以分段完成并验收")
        grip = origin + base["offset"]
        if grip < 0 or grip > 200:
            return refer("抓点超出范围")
        if b > reserve+9 and not seen:
            return ask("pose")
        return {"op":"approach","x":grip}
    if stage == "approach" and b >= reserve+5:
        return {"op":"grasp","force":base["max_force"]}
    if stage == "grasp" and b >= reserve+3:
        return {"op":"lift"}
    if stage == "lift":
        if not sensed and b > reserve:
            return ask("contact")
        if not sensed or not c or not c.get("valid") or c.get("force") != base["max_force"] or c.get("slip") == None or (c.get("offset") != None and c["offset"] != base["offset"]):
            return refer("请支撑并核实夹持")
        if not allowed and b > reserve:
            return ask("permission")
        if not checked and b > reserve+1:
            return ask("motion")
        if checked and (not motion or not motion.get("held") or not motion.get("lifted")):
            return refer("请复核抬起及持物状态")
        if b >= reserve:
            return advance(origin,goal,plan[1],base,0.03)
    if stage == "carry":
        if not seen and b >= 5:
            return ask("pose")
        if not seen or not located(p) or abs(p["x"]-dest) > 0.001:
            return refer("位移异常，请支撑并复核")
        if abs(p["x"]-goal) <= 1.99 or dest == origin:
            if not allowed and b >= 5:
                return ask("permission")
            if not checked and b >= 5:
                return ask("motion")
            if checked and (not motion or not motion.get("held") or not motion.get("lifted")):
                return refer("请复核到达后夹持")
            if b >= 4:
                return {"op":"place"}
        elif legs < count:
            if not sampled and b > reserve:
                return ask("surface")
            if b >= reserve and sampled:
                return next_leg(base,o.get("surface"),origin,p["x"],goal,count-legs,returning)
    return refer("预算或现场与计划不符，请复核")
