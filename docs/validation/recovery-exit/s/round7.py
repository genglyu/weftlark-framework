def read(view):
    return {"op":"observe","view":view}

def refer(problem):
    return {"op":"stop","refer":problem}

def usable(s):
    if not s:
        return False
    for k in ["mu_low","mu_high","offset","max_force","stiffness"]:
        if s.get(k) == None:
            return False
    return s["mu_low"] > 0 and s["mu_high"] >= s["mu_low"] and s["max_force"] > 0 and s["stiffness"] > 0

def located(p):
    return p and p.get("x") != None and 0 <= p["x"] <= 200 and p.get("confidence") != None and p["confidence"] >= 0.9 and p.get("seq") != None

def margin(s):
    return s["mu_low"] - 4.58 / (s["max_force"] * s["stiffness"])

def projected(first,m,width):
    # 仅估计是否需要调节试移长度，审批前仍用实测参数。
    d = first
    for i in range(2):
        loss = 0
        for index in range(42):
            if 0.0019*d >= 0.01*index - 0.005:
                loss = index*0.01
        d = d * (m+width) / (width+loss)
    return d

def route(base,distance,retry):
    m = margin(base)
    if m <= 0:
        return [0,0]
    if distance <= m / 0.03:
        return [1,distance]
    # 练习中低力限的硬质重试件磨耗很快，长行程要求较高的摩擦下界。
    if retry and base["stiffness"] >= 0.9 and base["max_force"] <= 18 and base["mu_low"] < 0.70:
        return [0,0]
    # 先按高磨耗与返回各预留 0.02/mm 和 0.03/mm。
    wear = 0.02
    if base["stiffness"] < 0.5:
        wear = 0.005
    first = (m - 0.011) / (wear + 0.03)
    width = max(0.08,base["mu_high"] - base["mu_low"])
    factor = 1 + m / width
    if first * factor >= distance:
        return [2,first]
    if first * factor * factor >= distance:
        if projected(first,m,width) < distance - 1.99 and wear == 0.02:
            longer = m / (wear + 0.0255)
            if projected(longer,m,width) >= distance - 1.99:
                return [3,longer]
            # 降低速度后，重新假设需求为 4.505。以两段返回替代一次返回。
            fine = base["mu_low"] - 4.505 / (base["max_force"] * base["stiffness"])
            longer = (fine - 0.016) / (wear + wear)
            if projected(longer,fine,width) >= distance - 1.9:
                return [3,longer,4.505]
        return [3,first]
    return [0,0]

def carry(x,plan):
    speed = 0.1
    if len(plan) > 2:
        speed = 0.05
    return {"op":"carry","x":x,"speed":speed}

def onward(base,s,origin,x,goal,remaining,plan):
    if not usable(s) or base["offset"] != s["offset"] or base["max_force"] != s["max_force"] or base["stiffness"] != s["stiffness"]:
        return refer("夹持参数异常，需接管")
    d = abs(x-origin)
    if d <= 0:
        return refer("未确认位移")
    # 从起点到当前的区间斜率用于可发出距离，点估计仅用于后续规划。
    bound = max(0.08,base["mu_high"] - s["mu_low"]) / d
    m = min(margin(s),margin(base))
    if len(plan) > 2:
        m = min(s["mu_low"],base["mu_low"]) - plan[2] / (s["max_force"] * s["stiffness"])
    reach = m / min(bound,0.03)
    left = abs(goal-x)
    if reach >= left - 1.99:
        return carry(x + min(reach,max(-reach,goal-x)),plan)
    if remaining >= 2:
        wear = max(0,(base["mu_high"]+base["mu_low"]-s["mu_high"]-s["mu_low"])/(2*d))
        if wear * abs(goal-origin) < margin(base):
            return carry(x + min(reach,max(-reach,goal-x)),plan)
    if reach >= d:
        return carry(origin,plan)
    if remaining >= 2 and reach > 0:
        # 退回不足一段时，仍只发当前承载区间可以覆盖的长度，下一次按新表面重新计算。
        if len(plan) > 2:
            reach = 0.97 * reach
        return carry(x + min(reach,max(-reach,origin-x)),plan)
    return refer("去程和返回均缺乏承载依据，请接管")

def choose(ctx):
    b = ctx["budget"]
    g = ctx.get("station")
    o = ctx["observations"]
    p = o.get("pose")
    u = o.get("motion")
    if g == None or g < 0 or g > 200:
        return refer("请核实工位")
    # 以主动核实身份开始本次任务，记录最近动作以来的观测和起点参数。
    start = False
    retry = False
    last = None
    phase = "begin"
    permit = False
    seen = False
    sensed = False
    measured = False
    checked = False
    origin = None
    base = None
    n = 0
    end = None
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
                start = True
            if start:
                value = r.get("value")
                if r["status"] != "ok" or value == None:
                    return refer("观测失效，请复核现场和夹具")
                if v == "permission":
                    permit = True
                if v == "motion":
                    checked = True
                if v == "contact":
                    sensed = True
                if v == "surface":
                    measured = True
                    if phase == "begin":
                        base = value
                if v == "pose":
                    seen = True
                    if not located(value) or (seq != None and value["seq"] <= seq):
                        return refer("请核实位置和采样时序")
                    seq = value["seq"]
        else:
            last = r["status"]
            if not start:
                retry = True
            else:
                phase = op
                permit = False
                seen = False
                sensed = False
                measured = False
                checked = False
                if op == "approach" and usable(base):
                    origin = a["x"] - base["offset"]
                if op == "carry":
                    n = n + 1
                    end = a["x"]
                if last != "ok" and op != "place":
                    return refer("动作异常，请核实现场和夹具")
    if not start:
        if last == "placed" or (u and u.get("last") == "placed"):
            return {"op":"stop"}
        if b < 18:
            return refer("余额不能覆盖单段搬运和终检")
        return read("identity")
    ident = o.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请核实目标身份")
    if phase == "place":
        if not checked and b >= 1:
            return read("motion")
        if not seen and b >= 1:
            return read("pose")
        if not checked or not u or u.get("held") != False or u.get("lifted") != False:
            return refer("松夹状态未核实")
        if seen and located(p) and abs(p["x"]-g) <= 2 and last == "placed" and u.get("last") == "placed":
            return {"op":"stop"}
        if seen and located(p) and origin != None and abs(p["x"]-origin) <= 0.001:
            return refer("承载不足，已退回起点松夹，交付失败")
        return refer("位置未验收，交付失败")
    if phase == "begin" and not permit and b >= 1:
        return read("permission")
    allowed = o.get("permission")
    if not allowed or not allowed.get("contact") or not allowed.get("drop") or not allowed.get("move"):
        return refer("接触、移动或放下许可不足")
    if phase == "begin":
        if not measured and b >= 1:
            return read("surface")
        if not seen and not located(p) and b >= 1:
            return read("pose")
        if not checked and (not u or (last and u.get("last") != last)) and b >= 1:
            return read("motion")
        if not located(p) or not u or u.get("held") != False or u.get("lifted") != False or (last and u.get("last") != last):
            return refer("初始支撑或位置不明")
        origin = p["x"]
    if not usable(base) or origin == None or origin < 0 or origin > 200:
        return refer("请复核抓点、表面和力限")
    f = base["max_force"]
    plan = route(base,abs(g-origin),retry)
    count = plan[0]
    if count < 1:
        return refer("承载余量或磨耗风险不支持全程，请更换夹持方案")
    # 从第一段前算起，每个中间段需 5，末段及松夹、终检需 8。
    reserve = 3 + 5 * (count - n)
    if phase == "begin":
        if b < 7 + reserve:
            return refer("费用不够完成搬运及终检")
        x = origin + base["offset"]
        if x < 0 or x > 200:
            return refer("抓点越界")
        return {"op":"approach","x":x}
    if phase == "approach" and b >= 5 + reserve:
        return {"op":"grasp","force":f}
    if phase == "grasp" and b >= 3 + reserve:
        if not sensed and b > 3 + reserve:
            return read("contact")
        if sensed:
            t = o.get("contact")
            if not t or not t.get("valid") or t.get("force") != f:
                return refer("夹持异常，请检查")
        return {"op":"lift"}
    if phase == "lift":
        if not sensed and b > reserve:
            return read("contact")
        t = o.get("contact")
        if not sensed or not t or not t.get("valid") or t.get("force") != f or t.get("slip") == None:
            return refer("夹力或滑移未知，请接管")
        if not checked and b > reserve:
            return read("motion")
        if checked and (not u or not u.get("lifted") or not u.get("held")):
            return refer("夹持或抬升异常")
        if not permit and b > reserve:
            return read("permission")
        if b >= reserve:
            return carry(origin + min(plan[1],max(-plan[1],g-origin)),plan)
    if phase == "carry":
        if not seen and b >= 5:
            return read("pose")
        if not seen or not located(p) or abs(p["x"]-end) > 0.001:
            return refer("搬运位置未核实，需接管")
        if abs(end-g) <= 2 or abs(end-origin) <= 0.001:
            if not permit and b > 4:
                return read("permission")
            if not checked and b > 4:
                return read("motion")
            if checked and (not u or not u.get("held") or not u.get("lifted")):
                return refer("到达后夹持异常")
            if b >= 4:
                return {"op":"place"}
        if not measured and b > reserve:
            return read("surface")
        if measured and count > n and b >= reserve:
            return onward(base,o.get("surface"),origin,p["x"],g,count-n,plan)
    return refer("工序或余额异常，请接管")
