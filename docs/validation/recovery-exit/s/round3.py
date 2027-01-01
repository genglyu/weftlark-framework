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
        return [3,first]
    return [0,0]

def carry(x):
    return {"op":"carry","x":x,"speed":0.1}

def onward(base,s,origin,x,goal,remaining,touch,slip):
    if not usable(s) or base["offset"] != s["offset"] or base["max_force"] != s["max_force"] or base["stiffness"] != s["stiffness"]:
        return refer("夹持参数异常，需接管")
    d = abs(x-origin)
    if d <= 0:
        return refer("未确认位移")
    # 从起点到当前的区间斜率用于可发出距离，点估计仅用于后续规划。
    bound = max(0.08,base["mu_high"] - s["mu_low"]) / d
    m = min(margin(s),margin(base))
    reach = m / min(bound,0.03)
    left = abs(goal-x)
    if reach >= left - 1.99:
        return carry(x + min(reach,max(-reach,goal-x)))
    if remaining == 1:
        if touch == None:
            return read("contact")
        if touch.get("valid") and touch.get("slip") != None and touch.get("force") == base["max_force"] and slip != None:
            # 历史 slip 与 0.7 * (1 - 区间中值) 的差绝对值通常不超过 0.008。
            # 按两次误差和另加 0.009 留量，由接触估计斜率上限。
            rate = max(0.025,touch["slip"] - slip + 0.025) / (0.7*d)
            if left * rate <= m:
                return carry(goal)
    if remaining >= 2:
        wear = max(0,(base["mu_high"]+base["mu_low"]-s["mu_high"]-s["mu_low"])/(2*d))
        if wear * abs(goal-origin) < margin(base):
            return carry(x + min(reach,max(-reach,goal-x)))
    if reach >= d:
        return carry(origin)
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
    slip = None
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
                    if phase == "lift":
                        slip = value.get("slip")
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
            return carry(origin + min(plan[1],max(-plan[1],g-origin)))
    if phase == "carry":
        if b == 4 and (abs(end-g) <= 2 or abs(end-origin) <= 0.001):
            return {"op":"place"}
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
        if measured and count > n and (b >= reserve or (sensed and b >= 7)):
            touch = None
            if sensed:
                touch = o.get("contact")
            if b == reserve and n == count - 1:
                return onward(base,o.get("surface"),origin,p["x"],g,count-n,touch,slip)
            if sensed and b >= 7:
                return onward(base,o.get("surface"),origin,p["x"],g,count-n,touch,slip)
            return onward(base,o.get("surface"),origin,p["x"],g,count-n,touch,slip)
    return refer("工序或余额异常，请接管")
