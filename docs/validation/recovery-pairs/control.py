# Informed positive control for the discrete laboratory only. The second
# carry is an experimental proposal without a full remaining-route proof.


def refer(reason):
    return {"op": "stop", "refer": reason}


def supports_probe(surface, force):
    # Bench readings are on the ppm, mN and 0.001 stiffness grids or coarser.
    low = surface.get("mu_low")
    stiffness = surface.get("stiffness")
    if low is None or stiffness is None or force is None:
        return False
    if low < 0 or stiffness <= 0 or force <= 0:
        return False
    lower_ppm = max(10000, (low * 1000000 + 0.5) // 1 - 30000 * 2)
    force_mn = (force * 1000 + 0.5) // 1
    stiffness_milli = (stiffness * 1000 + 0.5) // 1
    # 1 mm/s and 1 mN margin. Check the worst endpoint of the first 2 mm.
    return lower_ppm * force_mn * stiffness_milli >= (4500 + 25 + 1) * 1000000000


def choose(ctx):
    # The first identity query marks this attempt, after the inherited history.
    route = [
        "identity", "permission", "pose", "motion", "surface",
        "approach", "grasp", "contact", "lift", "motion", "probe",
        "pose", "motion", "surface", "resume", "pose", "motion", "place",
    ]
    step = 0
    before = None
    destination = None
    for row in ctx["history"]:
        action = row["action"]
        result = row["result"]
        if result["status"] == "placed":
            return {"op": "stop"}
        if not step and action != {"op": "observe", "view": "identity"}:
            continue
        if result["status"] != "ok":
            return refer("Action or observation failed. Check custody.")
        if result.get("view") == "surface" and destination is None:
            before = result["value"]
        if action["op"] == "carry":
            destination = action["x"]
        step = step + 1
    # Twelve reads, four actions at two and two carries at three.
    if not step and ctx["budget"] < 26:
        return refer("Insufficient budget for the full sequence.")
    if step >= len(route):
        return refer("Unconfirmed release.")
    stage = route[step]
    if stage in ("identity", "permission", "pose", "motion", "surface", "contact"):
        return {"op": "observe", "view": stage}
    obs = ctx["observations"]
    identity = obs.get("identity") or {}
    permission = obs.get("permission") or {}
    if identity.get("valid") is not True or identity.get("match") != "yes":
        return refer("Verify identity.")
    for key in ("move", "contact", "drop"):
        if permission.get(key) is not True:
            return refer("Verify permissions.")
    x = (obs.get("pose") or {}).get("x")
    motion = obs.get("motion") or {}
    station = ctx["station"]
    if x is None or not before or not 0 <= station <= 200:
        return refer("Missing position or surface information.")
    limit = before.get("max_force")
    if stage in ("approach", "grasp"):
        if motion.get("held") is not False or motion.get("lifted") is not False:
            return refer("Check initial custody.")
        offset = before.get("offset")
        if offset is None or not 0 <= x + offset <= 200 or abs(station - x) < 2:
            return refer("Check the approach and available travel.")
        if not supports_probe(before, limit):
            return refer("Cannot establish first-segment capacity before grasp.")
        if stage == "approach":
            return {"op": "approach", "x": x + offset}
        return {"op": "grasp", "force": limit}
    if stage in ("lift", "probe"):
        contact = obs.get("contact") or {}
        force = contact.get("force")
        if contact.get("valid") is not True or force is None or not supports_probe(before, min(force, limit)):
            return refer("Check measured grip and custody.")
        if stage == "lift":
            return {"op": "lift"}
    if motion.get("held") is not True or motion.get("lifted") is not True:
        return refer("Check holding and lift.")
    if stage == "probe":
        # Offset applies to the empty tool only. Travel is measured from the item.
        return {"op": "carry", "x": x + (2 if station > x else -2), "speed": 1}
    if x != destination:
        return refer("Check position and custody after transport.")
    if stage == "resume":
        after = obs.get("surface") or {}
        if after.get("mu_low") != before["mu_low"]:
            return refer("Surface reading changed or missing. Item still held. Arrange assistance.")
        return {"op": "carry", "x": station, "speed": 1}
    if stage == "place" and x == station:
        return {"op": "place"}
    return refer("Check delivery position and custody.")
