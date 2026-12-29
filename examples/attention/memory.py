"""Fit one local exception from successful reviewed corrections, outside execution."""

from dataclasses import asdict, dataclass

from weftlark.lock import canonical, parse, require

from . import feedback as fb

MIN_SUPPORT = 8
CHECKS = {"memory": "immediate", "confirm": "hold", "active": "turn"}


def features(motion):
    rotation = motion.rotation_mrad()
    if rotation is None:
        return None
    return {
        "shoulder_mrad": motion.delta[0],
        "elbow_mrad": motion.delta[1],
        "seen_urad": round(1000 * rotation),
    }


@dataclass(frozen=True)
class Example:
    evidence: str
    view: str
    parent: str
    assumed: int
    corrected: int
    values: dict


def extract(store, key):
    """Use only publications already replayed by the evaluator.

    Outcome gates eligibility. No scene labels or simulator coordinates become features.
    A single changed prediction or an unconsumed recommendation is insufficient.
    """
    trace = parse(store.read(key))
    events, row = trace["events"], trace["row"]
    if (
        row["result"] != "success"
        or row["asks"] != ["motion_conflict"]
        or row["contradictions"] != [1]
        or len(row["resumes"]) != 1
    ):
        return None
    comparisons = [e for e in events if e["op"] == "compare"]
    if (
        len(comparisons) < 2
        or comparisons[0]["state"] != "contradicted"
        or any(e["state"] != "consistent" for e in comparisons[1:])
    ):
        return None
    first, second = [parse(store.read(e["prediction"])) for e in comparisons[:2]]
    before = parse(store.read(first["basis"]))
    frame = parse(store.read(comparisons[0]["packet"]))["frame"]
    after = parse(store.read(frame["evidence"]))
    sign = parse(store.read(first["model"]))["sign"]
    corrected = parse(store.read(second["model"]))["sign"]
    delta = tuple(
        b - a for a, b in zip(before["commanded_mrad"], after["commanded_mrad"], strict=True)
    )
    motion = fb.Motion(
        fb.pose(store.read(before["rgb"])), fb.pose(store.read(after["rgb"])), delta, sign
    )
    values = features(motion)
    if values is None or sign == corrected or not motion.supports(corrected, motion.after):
        return None
    return Example(key, before["rgb"], row["release"], sign, corrected, values)


def fit(examples, *, check="immediate"):
    """A rectangular support estimate with no extrapolation or tuned margin."""
    require(check in CHECKS.values(), "wrong_confirmation")
    require(len(examples) >= MIN_SUPPORT, "insufficient_support")
    for field in ("view", "evidence"):
        require(
            len({getattr(e, field) for e in examples}) == len(examples), "duplicate_support"
        )
    first = examples[0]
    require(
        first.assumed in (-1, 1)
        and first.corrected == -first.assumed
        and all(
            (e.parent, e.assumed, e.corrected) == (first.parent, first.assumed, first.corrected)
            for e in examples
        ),
        "mixed_support",
    )
    bounds = {}
    for field in first.values:
        values = [e.values[field] for e in examples]
        bounds[field] = [min(values), max(values)]
    return canonical(
        dict(
            version=1,
            check=check,
            parent=first.parent,
            assumed=first.assumed,
            corrected=first.corrected,
            bounds=bounds,
            support=[asdict(e) for e in examples],
        )
    )


def recall(candidate, motion):
    """One conditional correction. The caller still gates the next entire write."""
    if candidate is None or candidate["assumed"] != motion.assumed:
        return None
    values = features(motion)
    if values is None or not all(
        candidate["bounds"][k][0] <= v <= candidate["bounds"][k][1] for k, v in values.items()
    ):
        return None
    sign = candidate["corrected"]
    if sign != -motion.assumed or not motion.supports(sign, motion.after):
        return None
    return sign
