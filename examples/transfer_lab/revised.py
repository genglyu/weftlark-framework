"""保留旧仿射模型，按本机证据辨识局部命令区间的 x 偏移。"""

# 两个截面分别探测疑似上下边界的相邻整数。其余点检查零点和区内一致性。
# 此设计假设偏移区近似轴对齐，两个截面均穿过区内。假设不成立时拒绝拟合。
def _points():
    edges = [13, 14, 15, 16, 44, 45, 46, 47]
    return ([(t, 30) for t in edges] + [(30, t) for t in edges]
            + [(0, 0), (30, 30), (20, 20), (40, 40)])


def _old(p, u, v):
    # 原系数以 10000 为尺度，采用与旧程序相同的整数舍入。
    return (round((p['xu'] * u + p['xv'] * v + p['x0']) / 10000),
            round((p['yu'] * u + p['yv'] * v + p['y0']) / 10000))


def next_probe(base, rows):
    if base == None or base['bad'] != 0:
        return None
    points = _points()
    if len(rows) >= len(points):
        return None
    return points[len(rows)]


def _bounds(edges, residuals):
    active = [i for i in range(len(edges)) if abs(residuals[i]) > 6]
    if len(active) == 0:
        return None
    lo, hi = min(active), max(active)
    # 边界必须由相邻的内外读数夹住，避免凭空外推。
    if lo == 0 or hi == len(edges) - 1:
        return None
    if edges[lo] - edges[lo - 1] != 1 or edges[hi + 1] - edges[hi] != 1:
        return None
    for i in range(lo, hi + 1):
        if abs(residuals[i]) <= 6:
            return None
    return (edges[lo], edges[hi])


def fit(base, rows):
    points = _points()
    if base == None or base['bad'] != 0 or len(rows) != len(points):
        return None
    keys = ['xu', 'xv', 'x0', 'yu', 'yv', 'y0']
    p = {'bad': 0, 'lo_u': 0, 'hi_u': -1, 'lo_v': 0, 'hi_v': -1, 'shift': 0}
    for key in keys:
        if key not in base or base[key] < -2147483648 or base[key] > 2147483647:
            return None
        p[key] = base[key]
    residuals = []
    for i in range(len(points)):
        r = rows[i]
        if len(r) != 4 or (r[0], r[1]) != points[i]:
            return None
        if not isinstance(r[2], int) or not isinstance(r[3], int):
            return None
        x0, y0 = _old(base, r[0], r[1])
        # y 偏移超出噪声与旧模型容差时，当前模型缺证。
        if abs(r[3] - y0) > 4:
            return None
        residuals.append(r[2] - x0)
    if all(abs(d) <= 4 for d in residuals):
        return p
    if abs(residuals[17]) <= 6:
        return None
    edges = [13, 14, 15, 16, 44, 45, 46, 47]
    ub = _bounds(edges, residuals[0:8])
    vb = _bounds(edges, residuals[8:16])
    if ub == None or vb == None:
        return None
    p['lo_u'], p['hi_u'] = ub
    p['lo_v'], p['hi_v'] = vb
    inside = []
    for i in range(len(points)):
        u, v = points[i]
        if ub[0] <= u <= ub[1] and vb[0] <= v <= vb[1]:
            inside.append(residuals[i])
        elif abs(residuals[i]) > 4:
            return None
    if len(inside) < 3:
        return None
    ordered = sorted(inside)
    shift = ordered[len(ordered) // 2]
    if abs(shift) <= 6 or abs(shift) > 2147483647:
        return None
    if any(abs(d - shift) > 3 for d in inside):
        return None
    p['shift'] = shift
    return p


def predict(p, u, v):
    if p == None or p['bad'] != 0 or u == None or v == None:
        return None
    x, y = _old(p, u, v)
    if p['lo_u'] <= u <= p['hi_u'] and p['lo_v'] <= v <= p['hi_v']:
        x += p['shift']
    return (x, y)


def witness(p):
    # 两点不属于新增探测点、旧探测点或旧见证点，且位于疑似偏移区内部。
    return [(22, 26), (38, 34)]


def command(p, x, y):
    if p == None or p['bad'] != 0:
        return None
    a, b, c, d = p['xu'], p['xv'], p['yu'], p['yv']
    det = a * d - b * c
    if det == 0:
        return None
    best = None
    result = None
    # 分别反解区内和区外，按实际区域重新预测。每支最多检查 121 个格点。
    shifts = [0]
    if p['shift'] != 0:
        shifts.append(p['shift'])
    for shift in shifts:
        tx = 10000 * (x - shift) - p['x0']
        ty = 10000 * y - p['y0']
        u0 = round((d * tx - b * ty) / det)
        v0 = round((a * ty - c * tx) / det)
        for u in range(max(-100, u0 - 5), min(100, u0 + 5) + 1):
            for v in range(max(-100, v0 - 5), min(100, v0 + 5) + 1):
                px, py = predict(p, u, v)
                ex, ey = abs(px - x), abs(py - y)
                score = (max(ex, ey), ex + ey, u * u + v * v)
                if best == None or score < best:
                    best, result = score, (u, v)
    if best == None or best[0] > 4:
        return None
    return result
