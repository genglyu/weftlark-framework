"""Wrist camera circle detector and evolutionary branch search.

An executable branch is a list of linear coefficients, a pose-conditioned
suppression strength, and a set of locally fitted fingertip trajectories.
The image features are fixed across branches. All history is explicit.
"""
import hashlib
import json

import numpy as np


_RADII = np.arange(3, 11)
_PAD = int(_RADII[-1])
_SIDE = 64 + 2 * _PAD
_PLANE = _SIDE ** 2


def _stencils():
    """Group perimeter votes by the direction of one inward pixel."""
    y, x = np.mgrid[-_PAD:_PAD+1, -_PAD:_PAD+1]
    dist2 = x*x + y*y
    radius = _RADII[:, None, None]
    rid, y, x = np.where((dist2 <= radius**2) & (dist2 > (radius - 1)**2))
    x -= _PAD
    y -= _PAD
    stencils = []
    for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0),
                   (1, 1), (-1, 1), (1, -1), (-1, -1)):
        use = (np.sign(x) == dx) & (np.sign(y) == dy)
        offsets = rid * _PLANE - y * _SIDE - x
        stencils.append((-dy, -dx, offsets[use]))
    return tuple(stencils), np.bincount(rid)


_STENCILS, _PERIMETER = _stencils()
_ANGLE = np.arange(16)[None, :, None] * (np.pi / 8)
_LONG, _CROSS = np.mgrid[1:11, -2:3]
_FORWARD = _RADII[:, None, None] + _LONG.ravel()
_DX = np.rint(_FORWARD * np.cos(_ANGLE) - _CROSS.ravel() * np.sin(_ANGLE)).astype(int)
_DY = np.rint(_FORWARD * np.sin(_ANGLE) + _CROSS.ravel() * np.cos(_ANGLE)).astype(int)
_BOX_Y, _BOX_X = np.mgrid[-1:2, -1:2]


def _arcs(image):
    """Sparse circular Hough transform from dark red rims to brighter insides."""
    r, g, b = image.transpose(2, 0, 1)
    red = r - b > 65
    y, x = np.where(red)
    keys = (y + _PAD)*_SIDE + x + _PAD
    ri, gi, bi = r[y, x], g[y, x], b[y, x]
    votes = []
    for dy, dx, offsets in _STENCILS:
        j = (y + dy).clip(0, 63)
        i = (x + dx).clip(0, 63)
        # The blue channel sometimes clips to zero under dim illumination.
        valid = (red[j, i] & (np.abs(r[j, i] - ri - 20) <= 9)
                 & (np.abs(g[j, i] - gi - 20) <= 9)
                 & (b[j, i] - bi >= -5) & (b[j, i] - bi <= 31))
        votes.append((keys[valid, None] + offsets).ravel())
    hist = np.bincount(np.concatenate(votes))
    k = np.flatnonzero(hist >= 6)
    rid = k // _PLANE
    q = hist[k] / _PERIMETER[rid]
    x, y = k % _SIDE - _PAD, (k // _SIDE) % _SIDE - _PAD
    good = (x >= 1) & (x <= 62) & (y >= 1) & (y <= 62) & (q >= .27)
    x, y, rid, q = x[good], y[good], rid[good], q[good]
    chosen = []
    alive = np.ones(len(x), dtype=bool)
    # Favor a plausible object scale over isolated short sub-arcs.
    rank = q + .004*_PERIMETER[rid] - .08*(_RADII[rid] == 3)
    for i in np.argsort(-rank, kind="stable"):
        if alive[i]:
            chosen.append(i)
            alive &= (x - x[i])**2 + (y - y[i])**2 > 20
            if len(chosen) == 12:
                break
    return x[chosen], y[chosen], rid[chosen], q[chosen]


# bias, arc coverage above threshold, support at a complete rim, matching
# second tip, joint evidence, atypical radius, proximity to the image border.
_PRIOR = np.array([0., 10., -6.5, -4., -4., -4., -3.])
_SCALE = np.array([.45, 1.5, 1.1, 1.3, 1., 1., .8])


def _observe(frame, opening):
    """One frame only. Return center/radius, rim support and portable cues."""
    image = frame.astype(np.int16)
    x, y, rid, q = _arcs(image)
    if not len(x):
        return np.empty((0, 4 + len(_PRIOR))), float(opening)
    radius = _RADII[rid]
    # Look for a blue-gray shaft in any direction past the rim.
    blue = image[:, :, 2] - image[:, :, 0] >= 18
    u = x[:, None, None] + _DX[rid]
    v = y[:, None, None] + _DY[rid]
    available = (u >= 0) & (v >= 0) & (u < 64) & (v < 64)
    support = blue[v.clip(0, 63), u.clip(0, 63)] & available
    coverage = support.sum(axis=2) / np.maximum(35, available.sum(axis=2))
    # A real shaft starts at the rim. A nearby one can cross the search ray.
    attachment = support[:, :, :5].mean(axis=2)
    stem = (.25*coverage + .75*np.minimum(coverage, attachment)).max(axis=1)

    # A second tip can have nearly identical chroma even in a light gradient.
    mean = image[y[:, None] + _BOX_Y.ravel(), x[:, None] + _BOX_X.ravel()].mean(axis=1)
    delta = mean[:, None, :] - mean[None, :, :]
    color = np.sum((delta - delta.mean(axis=2, keepdims=True))**2, axis=2)
    likeness = np.exp(-color/55 - np.sum(delta**2, axis=2)/960
                      - .65*(radius[:, None] - radius)**2)
    np.fill_diagonal(likeness, 0.)
    mate = (likeness * q * stem).max(axis=1)
    # Normalize within this image, limiting the effect of a weak coincidence.
    mate = mate / max(.70, float(mate.max()))
    full = np.clip((q - .76) / .21, 0., 1.)
    edge = np.minimum.reduce([x, y, 63-x, 63-y])
    obs = np.column_stack((x, y, radius, q, np.ones(len(q)), q - .38,
                           stem*full, mate*full, stem*mate*(.35+.65*full),
                           np.minimum(2, np.maximum(0, np.abs(radius - 5) - 1)),
                           np.clip((5 - edge)/2., 0., 1.)))
    return obs, float(opening)


def _fit_pose(history, stage):
    """Fit unordered non-target tips as affine functions of jaw opening."""
    groups = []
    for (obs, opening), target, body in history:
        if body == stage:
            d2 = ((obs[:, :2] - target)**2).sum(axis=1)
            keep = (obs[:, 3] >= .67) & ((target[0] < 0) | (d2 > 16))
            groups.append((obs[keep, :3], opening))
    if not groups:
        return None
    count = int(np.median([len(row) for row, _ in groups]))
    if not 1 <= count <= 5:
        return None
    groups = [(row, op) for row, op in groups if len(row) == count]
    if not groups:
        return None
    positions = np.stack([row for row, _ in groups])
    # Choose the most spread-out direction for assigning the tip tracks.
    xy = positions[:, :, :2]
    centered = (xy - xy.mean(axis=1, keepdims=True)).reshape(-1, 2)
    axis = np.linalg.eigh(centered.T @ centered)[1][:, -1]
    order = np.argsort(xy @ axis, axis=1)
    positions = np.take_along_axis(positions, order[:, :, None], axis=1)
    op = np.array([o for _, o in groups])
    mean = positions.mean(axis=0)
    dt = op - op.mean()
    slope = np.einsum("t,tij->ij", dt, positions) / (dt @ dt + .002)
    spread = np.mean((positions - mean - dt[:, None, None]*slope)**2)
    return {"op": float(op.mean()), "center": mean.tolist(), "slope": slope.tolist(),
            "sigma": float(np.clip(1.65 + np.sqrt(spread), 1.65, 3.))}


def _alignment(obs, opening, poses):
    """Gate each local pose by agreement of the entire tip constellation."""
    match = np.zeros(len(obs))
    confidence = 0.
    for pose in poses:
        expected = np.array(pose["center"]) + (opening - pose["op"])*np.array(pose["slope"])
        residual = (obs[:, None, :3] - expected) / [pose["sigma"], pose["sigma"], 1.]
        affin = np.exp(-.5 * np.sum(residual**2, axis=2))
        gate = float((affin * obs[:, 3:4]).max(axis=0).mean())
        if gate > confidence:
            match = affin.max(axis=1)
            confidence = gate
    return match, confidence


def _logits(program, frame):
    obs, opening = frame
    values = obs[:, 4:] @ program["weights"]
    if len(obs) and program["poses"]:
        match, confidence = _alignment(obs, opening, program["poses"])
        # When all expected tips are accounted for, avoid penalizing an
        # additional disk merely because it is adjacent to the shaft.
        penalty = obs[:, 6:9] @ program["weights"][2:5]
        gate = np.clip((confidence - .47)/.39, 0., 1.)
        values -= gate * (program["strength"]*match + .87*(1.-match)*penalty)
    return values


def _locate(obs, values):
    if not len(values):
        return (-1, -1)
    i = int(values.argmax())
    if values[i] <= 0:
        return (-1, -1)
    return obs[i, :2]


def predict(state, rgb, opening):
    result = np.empty((len(rgb), 2), dtype=np.int16)
    for i, frame in enumerate(rgb):
        obj = _observe(frame, opening[i])
        result[i] = _locate(obj[0], _logits(state["program"], obj))
    return result


def _examples(history):
    x, y = [], []
    for (obs, _), target, _ in history:
        x.append(obs[:, 4:])
        y.append((target[0] >= 0) & (((obs[:, :2]-target)**2).sum(axis=1) <= 16))
    if not x:
        return np.empty((0, len(_PRIOR))), np.empty(0)
    return np.concatenate(x), np.concatenate(y).astype(float)


def _learn(data, center, regularization):
    """Fit a small penalized logistic classifier for cross-body use."""
    x, y = data
    beta = center.copy()
    prior = regularization / _SCALE**2
    for _ in range(5):
        p = 1. / (1. + np.exp(-np.clip(x @ beta, -30., 30.)))
        gradient = x.T @ (p - y) + prior*(beta - center)
        hessian = (x.T * (p*(1.-p))) @ x + np.diag(prior)
        beta -= np.linalg.solve(hessian, gradient)
    return beta


def _evaluate(program, history, stage):
    hits, loss, count = 0, 0., 0.
    for frame, target, body in history:
        obs = frame[0]
        values = _logits(program, frame)
        xy = _locate(obs, values)
        if target[0] < 0:
            success = xy[0] < 0
        else:
            success = xy[0] >= 0 and ((target - xy)**2).sum() <= 16
        weight = 1. if body == stage else .65
        hits += weight * success
        count += weight
        if len(obs):
            correct = (target[0] >= 0) & (((obs[:, :2]-target)**2).sum(axis=1) <= 16)
            loss += weight * np.logaddexp(0., np.where(correct, -values, values)).mean()
    # A bounded confidence tie-breaker, with accuracy as the primary criterion.
    drift = (np.array(program["weights"]) - _PRIOR) / _SCALE
    return float((hits - .1*np.tanh(loss + .0006*(drift @ drift)))/max(count, 1.))


def _branch(weights, poses, strength):
    return {"weights": np.asarray(weights).tolist(),
            "poses": poses, "strength": float(strength)}


def step(state, rgb, opening, label, peers, seed, swapped):
    generation = 1 if state is None else state["generation"] + 1
    stage = (0 if state is None else state["stage"]) + int(swapped)
    history = [] if state is None else list(state["history"])
    for image, op, target in zip(rgb, opening, label):
        history.append((_observe(image, op), target.copy(), stage))

    poses = [_fit_pose(history, body) for body in range(stage+1)]
    poses = [pose for pose in poses if pose is not None]
    data = _examples(history)
    rng = np.random.default_rng(int(seed))
    current = _branch(_PRIOR, [], 0.) if state is None else state["program"]
    ancestry = [] if state is None else [state["id"]]
    elite = np.array(current["weights"])
    incoming = [json.loads(packet) for packet in peers]
    proposals = [("prior" if state is None else "retained", ancestry, current)]
    proposals.append(("local_fit", [], _branch(_learn(data, _PRIOR, .45), poses, 13.)))
    proposals.append(("recalibrate", ancestry, _branch(elite, poses, rng.uniform(10., 15.))))
    proposals.append(("portable", [], _branch(_learn(data, _PRIOR, .12), [], 0.)))
    proposals.append(("mutate", ancestry, _branch(
        _learn(data, elite + rng.normal(size=len(elite))*_SCALE*.55, .8),
        poses, rng.uniform(11., 16.))))
    # Exactly three recombination slots. Unfilled slots use an independently
    # perturbed prior. Draw the same random sequence with or without messages.
    for i in range(3):
        perturb = _SCALE*rng.normal(size=len(elite))
        weight = rng.uniform(.35, .85)
        parents = list(ancestry)
        donor = _PRIOR + perturb
        origin = "explore"
        if i < len(incoming):
            donor = np.array(incoming[i]["weights"]) + .12*perturb
            parents.append(incoming[i]["id"])
            origin = "peer_blend"
        base = (1.-weight)*elite + weight*donor
        params = _learn(data, base, rng.uniform(.25, 1.2))
        proposals.append((origin, parents, _branch(params, poses, rng.uniform(10., 16.))))

    records = []
    for idx, (origin, parents, program) in enumerate(proposals):
        desc = json.dumps([generation, int(seed), idx, program], sort_keys=True)
        key = hashlib.sha256(desc.encode("utf8")).hexdigest()[:20]
        records.append({"id": key, "parents": parents, "origin": origin,
                        "program": program, "score": _evaluate(program, history, stage)})
    winner = max(records, key=lambda item: item["score"])
    new = {"generation": generation, "stage": stage, "history": history,
           "id": winner["id"], "program": winner["program"]}
    # Keep images, labels, individual features and body calibration strictly local.
    packet = json.dumps({"id": new["id"], "weights": new["program"]["weights"]},
                        separators=(",", ":")).encode("ascii")
    return new, packet, {"generation": generation, "selected": new["id"],
                         "candidates": records}
