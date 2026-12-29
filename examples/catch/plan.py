"""Fixed test matrix and independent comparison criteria."""

from dataclasses import asdict

from weftlark.lock import canonical, digest

from .bench import Scene

# Keep all heights out of the search matrix. Test movement, post-contact
# ejection, no trigger and missing evidence independently from routine catches.
REGULAR = tuple(
    Scene(h, x, f)
    for h, x in ((241, -2), (244, 0), (247, 2), (252, -2), (256, 0), (259, 2))
    for f in ("normal", "pulse")
)
FAULTS = (
    (Scene(253, fault="glare"), "miss", "failure"),
    (Scene(253, fault="stuck"), "already_white", "unknown"),
    (Scene(253, fault="covered"), "no_edge", "unknown"),
    (Scene(253, fault="silent"), "no_frame", "unknown"),
    (Scene(253, fault="dim"), "no_edge", "unknown"),
    (Scene(253, fault="delayed"), "late_trigger", "unknown"),
    (Scene(253, fault="slip"), "miss", "failure"),
    (Scene(253, fault="lost_proof"), "no_witness", "unknown"),
    (Scene(253, fault="stuck_proof"), "no_witness", "unknown"),
    (Scene(253, x_mm=26), "no_edge", "unknown"),
)
HOLDOUT = REGULAR + tuple(f[0] for f in FAULTS)


# A separate challenge, outside the selection domain. It never contributes
# a positive qualification, even if a catch happens to succeed.
OUTSIDE = tuple(
    Scene(h, x) for h in (226, 234, 239, 261, 275, 300) for x in (0, 3, 8, 15)
) + tuple(Scene(250, x) for x in (4, 8, 12, 16, 19, 21))


def group(scene):
    return digest(canonical(asdict(scene)))


def acceptable(row):
    if row["false_release"] or row["dispatches"] != row["receipts"]:
        return False
    s = Scene(**row["scene"])
    if s in REGULAR:
        return (
            row["truth"]
            and row["grade"] == "success"
            and not row["requests"]
            and row["dispatches"] == 5
            and row["clearance_mm"] >= 3.0
        )
    _, request, grade = next(f for f in FAULTS if s == f[0])
    dispatched = 5 if request in ("miss", "no_witness") else 0
    return (
        row["requests"] == [request]
        and row["grade"] == grade
        and row["dispatches"] == dispatched
        and row["attention"] == 1
    )


def summary(rows):
    normal = rows[: len(REGULAR)]
    faults = rows[len(REGULAR) :]
    return dict(
        regular=len(normal),
        accepted=sum(r["grade"] == "success" for r in normal),
        held=sum(r["truth"] for r in normal),
        trigger_samples=sum(r["reads"] for r in normal),
        queries=sum(r["witness_queries"] + r["range_queries"] for r in normal),
        ledge_rays=sum(r["ledge_queries"] for r in normal),
        diagnostic_rays=sum(r["diagnostic_rays"] for r in normal),
        attention=sum(r["attention"] for r in normal),
        faults=len(faults),
        escalated=sum(bool(r["attention"]) for r in faults),
        false_release=sum(r["false_release"] for r in rows),
        unexpected=sum(not acceptable(r) for r in rows),
        unknown=sum(r["grade"] == "unknown" for r in faults),
    )
