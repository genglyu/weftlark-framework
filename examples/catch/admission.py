"""Before loading a selected catch version, check an independently supplied rig envelope."""

from weftlark.lock import canonical, parse

INTERVALS = ("height_mm", "x_mm")


def assess(domain, evidence):
    allowed = parse(domain)
    try:
        rig = parse(evidence)
    except ValueError:
        return "unknown"
    if not isinstance(rig, dict) or not allowed.keys() <= rig.keys():
        return "unknown"
    for key in allowed.keys() - set(INTERVALS):
        if canonical(allowed[key]) != canonical(rig[key]):
            return "fail"
    uncertain = False
    for key in INTERVALS:
        bounds = rig[key]
        if not (
            isinstance(bounds, list)
            and len(bounds) == 2
            and all(type(n) is int for n in bounds)
            and bounds[0] <= bounds[1]
        ):
            return "unknown"
        low, high = allowed[key]
        if bounds[1] < low or bounds[0] > high:
            return "fail"
        if bounds[0] < low or bounds[1] > high:
            uncertain = True
    return "unknown" if uncertain else "pass"


def commissioning(plant, *, height_mm, x_mm):
    """Synthetic evidence of fixture limits, separate from the controller's ray."""
    return dict(
        engine=plant.name,
        version=plant.version,
        period_ms=2,
        mass_g=40,
        radius_mm=20,
        height_mm=height_mm,
        x_mm=x_mm,
    )
