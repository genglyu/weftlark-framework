"""Offline checks of registered camera fragments and three-process timestamps."""

from __future__ import annotations

import gzip
import json
from collections import Counter, defaultdict
from itertools import combinations

from ..peer.projection import digest, inverse, near, pose, sha

INDEX = "f8f683de683fabcceeb8effff67267622666c2969ab281ffa13fcb3454791b92"
FILES = """
tools/fragments.py tools/ring.py tools/fairness.py tools/local_order.py
inputs/pair.json inputs/triple.json inputs/ring.json inputs/fairness.json inputs/local_order.json inputs/portal.json
data/site/catalog/maps/cnc1.json data/site/catalog/maps/cnc2.json data/site/panels.json data/site/world.json
data/pair-seeds/records.jsonl data/pair-repeat/records.jsonl data/triple-final/readings.jsonl
data/ring/results.jsonl data/ring/groups.json data/fairness/batches.json data/fairness/subsets.jsonl
data/order/changes.jsonl data/order/summary.json
""".split()
MS = 1_000_000


def verify(root):
    paths = list(FILES)
    for folder in ("data/pair-seeds/records", "data/pair-repeat/records", "data/ring/examples"):
        paths.extend(str(p.relative_to(root)) for p in (root / folder).glob("*.json.gz"))
    hashes = {p: sha((root / p).read_bytes()) for p in paths}
    if len(hashes) != 273 or digest(hashes) != INDEX:
        raise ValueError("unexpected archive contents")


def rows(path):
    with path.open("rb") as stream:
        yield from map(json.loads, stream)


def packed(path):
    with gzip.open(path) as stream:
        return json.load(stream)


def lasers(capture):
    signatures = {}
    for endpoint in "CDE":
        profile = capture["profiles"][endpoint]
        stamps = (60, 185) if endpoint == "C" else (40, 165)
        for pair, start in zip(profile["pairs"], stamps, strict=True):
            assert [(h["side"], h["header_ns"]) for h in pair] == [
                ("front", start * MS),
                ("back", (start + 17) * MS),
            ]
            assert all(h["healthy"] and h["points"] for h in pair)
        signatures[endpoint] = digest(profile)
    return signatures


def compare(measurement, reference):
    assert all(measurement[k] == v for k, v in reference.items() if k != "poses")
    poses = measurement["poses"]
    assert poses.keys() == reference["poses"].keys()
    assert all(near(v, reference["poses"][k], 1e-9, 1e-9) for k, v in poses.items())


def combine(*sources):
    if any(s["conflict"] for s in sources):
        return "conflict"
    roles = set()
    for kind in ("carrier", "item"):
        estimates = [s["poses"][kind] for s in sources if kind in s["support"]]
        if estimates:
            roles.add(kind)
        assert all(near(x, y) for x, y in combinations(estimates, 2))
    return "seen" if len(roles) == 2 else "unknown"


def source(photo, camera, panels, fixes, order, expected):
    # Preserve multiplicity. Two detections with the same printed label can
    # refer to two different physical objects.
    frames = {f["angle"]: f for f in photo["frames"] if f["healthy"]}
    assert sorted(f["angle"] for f in photo["frames"]) == list(range(0, 360, 45))
    assert photo["complete"] is (len(frames) == 8)
    boxes, bodies, codes = [], [], []
    for hit in photo["readings"]:
        angle, label = hit["angle"], hit["value"]
        if angle not in frames or not any(
            dict(h, angle=angle) == hit for h in frames[angle]["hits"]
        ):
            continue
        codes.append(label)
        located = pose(camera, hit["camera_from_tag"])
        if label.startswith("tray."):
            boxes.append((label, located))
        if label in panels:
            assert panels[label]["target"] == "C"
            bodies.append(pose(located, inverse(panels[label]["base_from_tag"])))
    support, conflict, poses = [], [], {}
    if bodies:
        assert all(near(a, b, 0.085, 0.045) for a, b in combinations(bodies, 2))
        poses["carrier"] = bodies[0]
        assert all(near(f["pose"], bodies[0]) for f in fixes)
        support.append("carrier")
    if len(boxes) > 1:
        conflict.append("multiple_trays")
    elif boxes:
        label, poses["item"] = boxes[0]
        if label != order:
            conflict.append("other_tray")
        elif not near(poses["item"], expected):
            conflict.append("outside_read_zone")
        else:
            support.append("item")
    return dict(support=support, conflict=conflict, poses=poses, codes=codes, reason="measured")


def views(root):
    verify(root)
    data = root / "data"
    panels = json.loads((data / "site/panels.json").read_bytes())
    lenses = json.loads((data / "site/world.json").read_bytes())["base_from_camera"]
    tray = json.loads((root / "inputs/portal.json").read_bytes())["tray"]
    assert (tray["max_error_m"], tray["max_error_rad"]) == (0.095, 0.055)
    rooms = {}
    for unit, site in zip(("cnc1", "cnc2"), tray["plate_pose"], strict=True):
        doc = json.loads((data / f"site/catalog/maps/{unit}.json").read_bytes())
        rooms[unit] = (
            doc["ports"]["output"]["region_from_neighbor"],
            pose(inverse(doc["site_from_region"]), site),
            digest([doc, panels, lenses, tray]),
        )
    scenes, catalog = {}, defaultdict(Counter)
    identical, incomplete = Counter(), Counter()
    for folder in ("pair-seeds", "pair-repeat"):
        for row in rows(data / f"{folder}/records.jsonl"):
            case, unit = row["case"], row["unit"]
            assert case not in scenes
            capture = packed(data / f"{folder}/records/{case}.json.gz")
            scans = lasers(capture)
            fitted = capture["fitted"]
            assert all(len(f["fits"]) == 2 and f["pose"] for f in fitted.values())
            transform, expected, registration = rooms[unit]
            pair = {}
            for name, report in row["outcomes"].items():
                sources = {}
                for eye, photo in capture["photos"][name].items():
                    if not photo["complete"]:
                        incomplete[(name, eye)] += 1
                    raw = digest(photo)
                    assert report["ids"][eye] == raw
                    camera = pose(transform, pose(fitted[eye]["pose"], lenses[eye]))
                    measured = source(
                        photo, camera, panels, fitted["C"]["fits"], "tray." + unit, expected
                    )
                    compare(measured, report["sources"][eye])
                    assert combine(measured) == report[eye]
                    sources[eye] = dict(
                        raw=raw, scan=scans[eye], registration=registration, **measured
                    )
                result = combine(*sources.values())
                assert result == report["union"]
                catalog[name][result] += 1
                pair[name] = sources
            assert pair["screen"]["D"]["support"] == ["carrier"]
            assert pair["screen"]["E"]["support"] == ["item"]
            copies = [x for x in pair["duplicate"]["E"]["codes"] if x.startswith("tray.")]
            assert copies == ["tray." + unit] * (2 if unit == "cnc1" else 1)
            if capture["photos"]["duplicate"] == capture["photos"]["screen"]:
                assert pair["duplicate"] == pair["screen"]
                identical[unit] += 1
            scenes[case] = pair
    assert len(scenes) == 128 and identical == {"cnc2": 64}
    assert incomplete == {("clear", "E"): 29}
    return scenes, dict(
        pairs=len(scenes),
        conditions=catalog,
        duplicate_equals_screen=identical,
        incomplete_clear_E=incomplete["clear", "E"],
    )


def timing(root, scenes):
    measured, passed, stats = {}, defaultdict(set), defaultdict(Counter)
    for row in rows(root / "data/triple-final/readings.jsonl"):
        case, mode = row["case"], row["mode"]
        sources = scenes[case]["screen"]
        for eye, ref in row["roles"].items():
            compare(sources[eye], ref)
            job = row["observers"][eye]
            decode = 215 if mode == "staggered" and eye == "E" else 125
            times = job["clock"]
            assert [(t["release"], t["label"]) for t in times] == sorted(
                [(62 * MS, "laser"), (187 * MS, "laser"), (decode * MS, "decode")]
            )
            assert times[-1]["finish"] <= job["sent_ns"] <= job["arrived_ns"] - 20 * MS
            assert row["local_ns"] <= job["arrived_ns"] <= job["read_ns"] <= row["ready"]
        assert row["recipient"][-1]["finish"] <= row["local_ns"]
        for tasks in (row["recipient"], *(j["clock"] for j in row["observers"].values())):
            previous = 0
            for job in tasks:
                assert max(previous, job["release"]) <= job["start"] <= job["finish"]
                previous = job["finish"]
        assert combine(*sources.values()) == row["geometry"] == "seen"
        assert (
            row["ready"] >= 249 * MS and max(270 * MS, row["ready"]) <= row["at"] <= row["end"]
        )
        assert row["end"] - row["at"] <= 2 * MS
        ready = row["ready"] <= 270 * MS
        bound = row["at"] + 2 * MS < 273 * MS
        usable = ready and bound and row["present"]
        assert usable is row["usable"] and (case, mode) not in measured
        measured[case, mode] = row
        stats[mode]["ready"] += ready
        stats[mode]["readings"] += 1
        stats[mode]["present_missing"] += not row["present"]
        stats[mode]["budget_missed_after_ready"] += ready and not bound
        stats[mode]["budget_missed_but_finished_early"] += (
            ready and not bound and row["end"] < 273 * MS
        )
        stats[mode]["usable"] += usable
        if usable:
            passed[mode].add(case)
    a, b = passed["staggered"], passed["parallel"]
    assert len(measured) == 256 and (len(a), len(b), len(a & b)) == (116, 111, 99)
    return measured, dict(
        arms=stats, both=len(a & b), staggered_only=len(a - b), parallel_only=len(b - a)
    )
