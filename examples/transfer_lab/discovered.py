"""二维滑台的仿射辨识与独立见证。"""

# 来源的四角差分显示两轴均有交叉耦合，中心读数显示零点偏移。
# 各轴先采用独立仿射模型，系数乘 10000 后存为 i32 整数。
# 轴向正负探测分离增益与偏移，斜向探测检查明显的非线性。
def probes(sources):
    return [(0, 0), (90, 0), (-90, 0), (0, 90), (0, -90), (75, 75)]


def determinant(a, b, c, d, e, f, g, h, i):
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def fit_axis(readings, axis):
    rows = [(r[0], r[1], r[axis]) for r in readings
            if r[0] != None and r[1] != None and r[axis] != None
            and -100 <= r[0] <= 100 and -100 <= r[1] <= 100]
    if len(rows) < 3:
        return None
    uu = sum(u * u for u, v, z in rows)
    uv = sum(u * v for u, v, z in rows)
    vv = sum(v * v for u, v, z in rows)
    u1 = sum(u for u, v, z in rows)
    v1 = sum(v for u, v, z in rows)
    n = len(rows)
    uz = sum(u * z for u, v, z in rows)
    vz = sum(v * z for u, v, z in rows)
    z1 = sum(z for u, v, z in rows)
    den = determinant(uu, uv, u1, uv, vv, v1, u1, v1, n)
    if den == 0:
        return None
    a = determinant(uz, uv, u1, vz, vv, v1, z1, v1, n)
    b = determinant(uu, uz, u1, uv, vz, v1, u1, z1, n)
    c = determinant(uu, uv, uz, uv, vv, vz, u1, v1, z1)
    return (round(a * 10000 / den), round(b * 10000 / den), round(c * 10000 / den)
            )


def predict(params, u, v):
    if params == None or u == None or v == None:
        return None
    return (round((params['xu'] * u + params['xv'] * v + params['x0']) / 10000),
            round((params['yu'] * u + params['yv'] * v + params['y0']) / 10000))


def fit(readings, sources):
    # 使用返回的实际命令。各轴仅使用该轴有读数的样本。
    x = fit_axis(readings, 2)
    y = fit_axis(readings, 3)
    if x == None or y == None:
        return None
    params = {'xu': x[0], 'xv': x[1], 'x0': x[2],
              'yu': y[0], 'yv': y[1], 'y0': y[2], 'bad': 0}
    for value in params.values():
        if value < -2147483648 or value > 2147483647:
            return None
    # 保留拟合内部矛盾，禁止把不适用的模型作为已接受模型。
    for r in readings:
        p = predict(params, r[0], r[1])
        if p != None:
            for j in range(2):
                if r[j + 2] != None and abs(p[j] - r[j + 2]) > 4:
                    params['bad'] = 1
    return params


def witness(params):
    # 内部非轴向位置，与拟合命令分离，检验未参与拟合的预测。
    return [(55, -45), (-55, 45)]


def validate(params, readings):
    if params == None:
        return 'unknown'
    if params['bad'] != 0:
        return 'reject'
    complete = 0
    for r in readings:
        p = predict(params, r[0], r[1])
        if p == None:
            continue
        for j in range(2):
            if r[j + 2] != None and abs(p[j] - r[j + 2]) > 4:
                return 'reject'
        if r[2] != None and r[3] != None:
            complete += 1
    if complete < 2:
        return 'unknown'
    return 'accept'


def command(params, x, y):
    if params == None or params['bad'] != 0:
        return None
    a, b = params['xu'], params['xv']
    c, d = params['yu'], params['yv']
    det = a * d - b * c
    if det == 0:
        return None
    tx = 10000 * x - params['x0']
    ty = 10000 * y - params['y0']
    u0 = round((d * tx - b * ty) / det)
    v0 = round((a * ty - c * tx) / det)
    # 在逆解附近检查整数格点。超出行程或误差容限则保留未知。
    best = None
    result = None
    for u in range(max(-100, u0 - 3), min(100, u0 + 3) + 1):
        for v in range(max(-100, v0 - 3), min(100, v0 + 3) + 1):
            px, py = predict(params, u, v)
            ex, ey = abs(px - x), abs(py - y)
            score = (max(ex, ey), ex + ey, u * u + v * v)
            if best == None or score < best:
                best = score
                result = (u, v)
    if best == None or best[0] > 4:
        return None
    return result
