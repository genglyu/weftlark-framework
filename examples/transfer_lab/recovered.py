"""逐机仿射基线和局部偏移候选。所有状态通过参数传递。"""

_KEYS = ('xu', 'xv', 'x0', 'yu', 'yv', 'y0')
_OLD = ((0, 0), (90, 0), (-90, 0), (0, 90), (0, -90),
        (75, 75), (55, -45), (-55, 45))
_SEEDS = ((0, 0), (50, 50), (-50, -50), (50, -50), (-50, 50),
          (0, 50), (50, 0), (0, -50), (-50, 0), (25, 25),
          (-25, -25), (25, -25), (-25, 25), (75, 75),
          (75, -75), (-75, 75), (-75, -75), (0, 75),
          (75, 0), (0, -75), (-75, 0))


def _valid(base):
    if not isinstance(base, dict) or 'bad' not in base or base['bad'] != 0:
        return False
    for k in _KEYS:
        if k not in base or not isinstance(base[k], int):
            return False
        if base[k] < -2147483648 or base[k] > 2147483647:
            return False
    return True


def _old(p, u, v):
    return (round((p['xu'] * u + p['xv'] * v + p['x0']) / 10000),
            round((p['yu'] * u + p['yv'] * v + p['y0']) / 10000))


def _read(base, rows):
    if not _valid(base) or not isinstance(rows, (list, tuple)) or len(rows) > 20:
        return None
    good, changed, seen = [], [], []
    for r in rows:
        if not isinstance(r, (list, tuple)) or len(r) != 4:
            return None
        if not all(isinstance(t, int) for t in r):
            return None
        u, v, x, y = r
        if u < -100 or u > 100 or v < -100 or v > 100:
            return None
        px, py = _old(base, u, v)
        dx, dy = x - px, y - py
        e = max(abs(dx), abs(dy))
        if e <= 3:
            good.append((u, v))
        elif e > 6:
            changed.append((u, v, dx, dy))
        else:
            return None
        seen.append((u, v))
    for u, v in good:
        for a, b, dx, dy in changed:
            if u == a and v == b:
                return None
    return good, changed, seen


def _limits(good, changed):
    if len(changed) == 0:
        return None
    lu = min(r[0] for r in changed)
    hu = max(r[0] for r in changed)
    lv = min(r[1] for r in changed)
    hv = max(r[1] for r in changed)
    ou, pu, ov, pv = -100, 100, -100, 100
    for u, v in good:
        if lu <= u <= hu and lv <= v <= hv:
            return None
        if lv <= v <= hv:
            if u < lu:
                ou = max(ou, u + 1)
            elif u > hu:
                pu = min(pu, u - 1)
        if lu <= u <= hu:
            if v < lv:
                ov = max(ov, v + 1)
            elif v > hv:
                pv = min(pv, v - 1)
    return ou, lu, hu, pu, ov, lv, hv, pv


def _shift(changed):
    if len(changed) == 0:
        return (0, 0)
    xs = sorted(r[2] for r in changed)
    ys = sorted(r[3] for r in changed)
    dx, dy = xs[len(xs) // 2], ys[len(ys) // 2]
    if max(abs(dx), abs(dy)) <= 6 or max(abs(dx), abs(dy)) > 2147483647:
        return None
    for u, v, x, y in changed:
        if max(abs(x - dx), abs(y - dy)) > 3:
            return None
    return dx, dy


def next_probe(base, rows):
    data = _read(base, rows)
    if data == None or len(rows) >= 20:
        return None
    good, changed, seen = data
    if _shift(changed) == None:
        return None
    if len(changed) > 0:
        limits = _limits(good, changed)
        if limits == None:
            return None
        ou, lu, hu, pu, ov, lv, hv, pv = limits
        cu, cv = (lu + hu) // 2, (lv + hv) // 2
        choices = []
        if ou < lu:
            t = (ou + lu - 1) // 2
            choices.append((lu - ou, t, cv))
        if hu < pu:
            t = (hu + pu + 1) // 2
            choices.append((pu - hu, t, cv))
        if ov < lv:
            t = (ov + lv - 1) // 2
            choices.append((lv - ov, cu, t))
        if hv < pv:
            t = (hv + pv + 1) // 2
            choices.append((pv - hv, cu, t))
        for width, u, v in sorted(choices, reverse=True):
            if (u, v) not in seen:
                return u, v
    for u, v in _SEEDS:
        if (u, v) not in seen:
            return u, v
    return None


def fit(base, rows):
    data = _read(base, rows)
    if data == None or len(rows) < 6:
        return None
    good, changed, seen = data
    shift = _shift(changed)
    if shift == None:
        return None
    p = dict((k, base[k]) for k in _KEYS)
    p['bad'] = 0
    p['mode'] = 0
    p['dx'], p['dy'] = shift
    if len(changed) > 0:
        limits = _limits(good, changed)
        if limits == None or len(changed) < 2:
            return None
        ou, lu, hu, pu, ov, lv, hv, pv = limits
        p['mode'] = 1
        p['ou'], p['lu'], p['hu'], p['pu'] = ou, lu, hu, pu
        p['ov'], p['lv'], p['hv'], p['pv'] = ov, lv, hv, pv
    p['n'] = len(seen)
    for i, pair in enumerate(seen):
        p['s' + str(i)] = (pair[0] + 100) * 201 + pair[1] + 100
    return p


def _region(p, u, v):
    if p['mode'] == 0:
        return 0
    if p['lu'] <= u <= p['hu'] and p['lv'] <= v <= p['hv']:
        return 1
    if u < p['ou'] or u > p['pu'] or v < p['ov'] or v > p['pv']:
        return 0
    return -1


def predict(p, u, v):
    if p == None or not isinstance(u, int) or not isinstance(v, int):
        return None
    if u < -100 or u > 100 or v < -100 or v > 100:
        return None
    region = _region(p, u, v)
    if region < 0:
        return None
    x, y = _old(p, u, v)
    if region == 1:
        x += p['dx']
        y += p['dy']
    return x, y


def witness(p):
    if p == None:
        return []
    used = set(_OLD)
    for i in range(p['n']):
        code = p['s' + str(i)]
        used.add((code // 201 - 100, code % 201 - 100))
    result = []
    for region in ((1, 0) if p['mode'] == 1 else (0, 0)):
        best, pair = None, None
        for u in range(-100, 101):
            for v in range(-100, 101):
                if (u, v) in used or _region(p, u, v) != region:
                    continue
                distance = min((u - a) * (u - a) + (v - b) * (v - b)
                               for a, b in used)
                if best == None or distance > best:
                    best, pair = distance, (u, v)
        if pair == None:
            return []
        result.append(pair)
        used.add(pair)
    return result


def command(p, x, y):
    if p == None or not isinstance(x, int) or not isinstance(y, int):
        return None
    if x < -55 or x > 55 or y < -55 or y > 55:
        return None
    best, result = None, None
    for u in range(-100, 101):
        for v in range(-100, 101):
            pred = predict(p, u, v)
            if pred == None:
                continue
            ex, ey = abs(pred[0] - x), abs(pred[1] - y)
            score = (max(ex, ey), ex + ey, u * u + v * v)
            if score[0] <= 3 and (best == None or score < best):
                best, result = score, (u, v)
    return result


def local(base, rows, x, y):
    if not isinstance(x, int) or not isinstance(y, int):
        return None
    if x < -55 or x > 55 or y < -55 or y > 55:
        return None
    data = _read(base, rows)
    if data == None:
        return None
    good, changed, seen = data
    if _shift(changed) == None:
        return None
    limits = _limits(good, changed) if len(changed) > 0 else None
    if len(changed) > 0 and limits == None:
        return None
    best, result = None, None
    for u in range(-100, 101):
        for v in range(-100, 101):
            px, py = _old(base, u, v)
            ex, ey = abs(px - x), abs(py - y)
            if max(ex, ey) > 3:
                continue
            safe = (u, v) in good
            if limits != None:
                ou, lu, hu, pu, ov, lv, hv, pv = limits
                if u < ou or u > pu or v < ov or v > pv:
                    safe = True
                else:
                    # 若扩展后的变化点包围框含正常点，该命令不可能在变化区。
                    a, b = min(lu, u), max(hu, u)
                    c, d = min(lv, v), max(hv, v)
                    for gu, gv in good:
                        if a <= gu <= b and c <= gv <= d:
                            safe = True
                            break
            if not safe:
                continue
            score = (max(ex, ey), ex + ey, u * u + v * v)
            if best == None or score < best:
                best, result = score, (u, v)
    return result
