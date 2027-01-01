def refer(message):
    return {"op": "stop", "refer": message}


def read(view):
    return {"op": "observe", "view": view}


def located(p):
    return p and p.get("x") != None and p["x"] >= 0 and p["x"] <= 200 and p.get("confidence") and p["confidence"] >= 0.9 and p.get("seq") != None


def usable(s):
    return s and s.get("offset") != None and s.get("max_force") and s["max_force"] > 0 and s.get("stiffness") and s["stiffness"] > 0 and s.get("mu_low") != None and s["mu_low"] >= 0 and s.get("mu_high") != None and s["mu_high"] >= s["mu_low"]


def margin(s):
    return s["mu_low"] - 5.1 / (s["max_force"] * s["stiffness"])


def span(reserve, rate):
    d = 0
    for i in range(1,201):
        if i * rate <= reserve:
            d = i
    return d


def route(s, length):
    reserve = margin(s)
    first = span(reserve,0.03)
    if first >= length and length > 0:
        return [length]
    if first == 0 or length <= 0:
        return []
    # 练习中偏心且力限乘刚度较小的物件出现过明显磨损。
    # 后段的估算依赖区间稳定，先排除这类多段任务。
    if s["offset"] != 0 and s["max_force"] * s["stiffness"] <= 18:
        return []
    width = max(0.01,s["mu_high"]-s["mu_low"])
    second = span(reserve,width / first)
    if first + second >= length:
        return [first,length-first]
    if second == 0:
        return []
    third = span(reserve,width / second)
    if first + second + third < length:
        return []
    return [first,second,length-first-second]


def choose(ctx):
    o = ctx["observations"]
    h = ctx["history"]
    b = ctx["budget"]
    goal = ctx["station"]
    motion = o.get("motion")
    pose = o.get("pose")
    contact = o.get("contact")
    surface = o.get("surface")
    spent = 0
    active = False
    phase = "start"
    permitted = False
    seen = False
    sampled = False
    checked = False
    sensed = False
    legs = 0
    origin = None
    base = None
    end = None
    for event in h:
        a = event["action"]
        r = event["result"]
        op = a["op"]
        if op == "observe" and a["view"] == "identity":
            active = True
        if active:
            if r["status"] != "ok" and r["status"] != "placed":
                return refer("请检查前次动作后的状态")
            if op == "observe":
                spent = spent + 1
                v = a["view"]
                if v == "permission":
                    permitted = True
                if v == "pose":
                    seen = True
                    if phase == "start" and located(r.get("value")):
                        origin = r["value"]["x"]
                if v == "surface":
                    sampled = True
                    if phase == "start":
                        base = r.get("value")
                if v == "motion":
                    checked = True
                if v == "contact":
                    sensed = True
            else:
                phase = op
                permitted = False
                seen = False
                sampled = False
                checked = False
                sensed = False
                spent = spent + 2
                if op == "carry":
                    spent = spent + 1
                    end = a["x"]
                    legs = legs + 1
    if goal == None or goal < 0 or goal > 200:
        return refer("请核对工位坐标")
    if not active:
        if b < 3 or (b < 18 and (not motion or motion.get("last") != "placed")):
            return refer("余额不足")
        return read("identity")
    ident = o.get("identity")
    if not ident or not ident.get("valid") or ident.get("match") != "yes":
        return refer("请现场确认身份")
    if phase == "place" or (phase == "start" and motion and motion.get("last") == "placed"):
        if b >= 1 and not checked:
            return read("motion")
        if b >= 1 and not seen:
            return read("pose")
        if not checked or not motion or motion.get("held") != False or motion.get("lifted") != False or motion.get("last") != "placed":
            return refer("请独立核实是否已松夹")
        if located(pose) and pose["x"] == goal:
            return {"op":"stop"}
        return refer("请检查放置点")
    if phase == "start":
        if not motion or motion.get("held") != False or motion.get("lifted") != False or b < 14:
            return refer("请核查余额和初态")
        if not permitted:
            return read("permission")
    permit = o.get("permission")
    if not permit or not permit.get("contact") or not permit.get("move") or not permit.get("drop"):
        return refer("请确认接触、移动和放下许可")
    if phase == "start":
        if not seen:
            return read("pose")
        if not sampled:
            return read("surface")
    if not usable(base) or origin == None:
        return refer("请测量起点、摩擦、刚度、偏心和力限")
    distance = abs(goal-origin)
    plan = route(base,distance)
    count = len(plan)
    force = base["max_force"]
    if count == 0:
        return refer("行程与承载余量不匹配，请更换夹持方案")
    # 扣除整条路线的基本费用，按余量安排许可复读。
    # spent 只统计身份核实起的历史，用于复原本次计划，动作仍只使用 b。
    extra = b+spent-12-5*count
    if phase == "start":
        if extra < 1:
            return refer("余额不足以完成搬运")
        x = origin+base["offset"]
        if x < 0 or x > 200:
            return refer("抓点超限")
        return {"op":"approach","x":x}
    if b < 2 or extra < 1:
        return refer("请接管并补充余额")
    if not permitted:
        if phase == "approach" and extra >= count+3:
            return read("permission")
        if phase == "grasp" and extra >= count+2:
            return read("permission")
        if phase == "lift":
            return read("permission")
        if phase == "carry" and extra >= legs+1:
            return read("permission")
    if phase == "approach":
        return {"op":"grasp","force":force}
    if phase == "grasp":
        return {"op":"lift"}
    if phase == "carry":
        if not seen:
            return read("pose")
        if not located(pose) or abs(pose["x"]-end)>0.001:
            return refer("请检查当前物件位置")
        if end == goal:
            return {"op":"place"}
        if not sampled:
            return read("surface")
        if not usable(surface) or surface["offset"] != base["offset"]:
            return refer("请接管并核实表面和偏心")
        if surface["mu_low"] != base["mu_low"] or surface["mu_high"] != base["mu_high"] or surface["stiffness"] < base["stiffness"] or surface["max_force"] < force:
            return refer("表面条件变化，请接管夹具")
    # 抬起后核对夹持力。每段之间检查实测位置与表面区间，
    # 已有接触读数只代表本次连续夹持的起点。
    if not sensed and legs == 0:
        return read("contact")
    if not contact or not contact.get("valid") or contact.get("force") != force or contact.get("slip") == None:
        return refer("请核实夹持")
    if legs >= count:
        return refer("请核查计划")
    x = goal
    if legs+1 < count:
        current = origin
        if end != None:
            current = end
        if current < goal:
            x = current+plan[legs]
        else:
            x = current-plan[legs]
    if x < 0 or x > 200 or b < 6:
        return refer("请检查位置和预算")
    return {"op":"carry","x":x,"speed":0.1}
