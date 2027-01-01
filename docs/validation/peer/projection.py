"""Rebuild read-only questions from the archived twin-bay measurements.

No SLAM code runs here. Truth, arm names and expected labels belong to replay.py.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
from copy import deepcopy
from dataclasses import dataclass
from itertools import combinations, product
from pathlib import Path

BAYS = ("bay.0", "bay.1")
POSITIONS = ("fit.0", "fit.1")
PROTOCOL = Path(__file__).resolve().parents[3] / "protocol"
MEASUREMENTS = {
    "data/twins/map.json": "0f81b42bad4e6f3621aed4b72df900d400cdf2fcaba3483be3630e9f0e85e292",
    "data/site/panels.json": "cf867ec1db5be79777f5d46bd1da9d69c663debb033bd73117a6abfbb4bded71",
    "data/site/world.json": "b993709976f3e0664769beaf3aeb447ac7d012e3522c24804bb4686472a3bbc5",
    "inputs/protocol.json": "67d7bfdf8429d280622fd26c28fab1d1e27db4cf42f015fe655bc5bb45d28150",
    "inputs/twins.json": "eae2057b08bb8e761ae133f351451cf01df10ef8074aa399a94516cd8e379985",
}
BUNDLES = "d90a13679c1404ec55d9525c4476ab1c3acd30848d2e4345e64537b620eba1b9"


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(canonical(value))


def pose(anchor, offset):
    x, y, yaw = anchor
    u, v, heading = offset
    c, s = math.cos(yaw), math.sin(yaw)
    return x + u * c - v * s, y + u * s + v * c, yaw + heading


def inverse(position):
    x, y, yaw = position
    return pose((0, 0, -yaw), (-x, -y, 0))


def errors(a, b):
    return math.dist(a[:2], b[:2]), abs(math.remainder(a[2] - b[2], math.tau))


def near(a, b, xy=0.095, yaw=0.055):
    distance, angle = errors(a, b)
    return distance <= xy and angle <= yaw


def bay(p):
    # Two enclosed 10 m squares centered at (-6, 0) and (6, 0).
    x, y, _ = p
    margin = 0.095
    if abs(y) < 5 - margin and 1 + margin < abs(x) < 11 - margin:
        return BAYS[int(x > 0)]
    return None


@dataclass(frozen=True)
class View:
    frames: tuple[str, ...]
    anchor: list[str]
    relative: list[tuple[str, str]]


def project(log, target, fixed, panels, observer_from_camera, options):
    # Only positive decoded reports are available to the receiver. A second
    # delivery or another angle on the same tag cannot add another vote.
    active = {f["angle"]: f for f in log["frames"] if f["healthy"] is True}
    assert log["complete"] and sorted(active) == list(range(0, 360, 45))
    frames = tuple(
        digest([angle, f["image"], f["depth"]]) for angle, f in sorted(active.items())
    )
    anchors, body, seen = [], [], set()
    for r in log["readings"]:
        a, code = r["angle"], r["value"]
        assert a in active and any(dict(h, angle=a) == r for h in active[a]["hits"])
        assert code not in seen
        seen.add(code)
        observer_from_tag = pose(observer_from_camera, r["camera_from_tag"])
        if code in fixed:
            anchors.append(pose(fixed[code], inverse(observer_from_tag)))
        else:
            record = panels[code]
            assert record["target"] == target
            body.append(pose(observer_from_tag, inverse(record["base_from_tag"])))

    # In this frozen fixture all bearings agree. Fail the audit on an
    # unexpected disagreement instead of choosing the most convenient tag.
    assert all(near(p, q, 0.085, 0.045) for p, q in combinations(body, 2))
    assert all(near(p, q) for p, q in combinations(anchors, 2))
    places = {bay(p) for p in anchors}
    assert None not in places
    assert all(bay(p) == bay(pose(p, observer_from_camera)) for p in anchors)
    edges = set()
    for token, option in zip(POSITIONS, options, strict=True):
        if not body or option["pose"] is None:
            continue
        fits = option["fits"]
        assert len(fits) == 2 and all(f["estimate_usable"] and f["pose"] for f in fits)
        # Given a target fit and an observer-to-target measurement, recover
        # the possible observer station, without using a witness or side.
        estimates = [pose(f["pose"], inverse(b)) for f, b in product(fits, body)]
        station = bay(estimates[0])
        if station is None or not all(
            bay(e) == bay(pose(e, observer_from_camera)) == station for e in estimates
        ):
            continue
        if not all(bay(f["pose"]) == station for f in fits):
            continue
        if station in places:
            # Check all marker/plate combinations against both local fits.
            assert all(near(f["pose"], pose(a, b)) for f, a, b in product(fits, anchors, body))
        edges.add((station, token))
    return View(frames, sorted(places), sorted(edges))


@dataclass(frozen=True)
class Bundle:
    target: str
    observer: str
    receiver: str
    run: str
    scans: list[str]
    options: tuple
    views: tuple[View, ...]


def source(run, sensor, seq, time_ns, payload):
    """Synthetic capture envelope. Equal payloads from one source keep one ID."""
    return digest(
        dict(
            run=run,
            sensor=sensor,
            instance=1,
            clock=sensor + ".clock",
            epoch=1,
            seq=seq,
            sampled_ns=str(time_ns),
            payload=payload,
        )
    )


def project_archive(root: Path):
    for name, expected in MEASUREMENTS.items():
        assert sha((root / name).read_bytes()) == expected, name
    folder = root / "data/twins"
    station = json.loads((folder / "map.json").read_bytes())
    assert station["motion_authorized"] is False
    fixed = {
        name.upper() + ":" + digest([r["binding"], r["placement"]])[:10].upper(): r[
            "region_from_tag"
        ]
        for name, r in station["tags"].items()
        if r["fixed"] is True
    }
    panels = json.loads((root / "data/site/panels.json").read_bytes())
    for code, plate in panels.items():
        revision = digest(
            ["sim-panel-1", plate["target"], plate["face"], plate["base_from_tag"]]
        )
        assert revision == plate["calibration"]
        assert code == plate["target"] + str(plate["face"]) + ":" + revision[:10].upper()
    jobs = json.loads((root / "inputs/protocol.json").read_bytes())["roles"]
    cameras = json.loads((root / "data/site/world.json").read_bytes())["base_from_camera"]
    paths = sorted((folder / "records").glob("*.json.gz"))
    assert len(paths) == 96 and digest({p.name: sha(p.read_bytes()) for p in paths}) == BUNDLES
    archive = {}
    for ordinal, path in enumerate(paths):
        run = f"offline.{ordinal}"
        case = path.name.removesuffix(".json.gz")
        target = case.split("-")[1]
        _, observer = jobs[target]
        with gzip.open(path) as stream:
            data = json.load(stream)
        # The archive also contains evaluator-only simulator state. Keep
        # only the local bundle, archived matcher results and camera reports.
        scans, priors, options = (data[k] for k in ("scans", "priors", "options"))
        receiver = digest([target, station, priors, scans])
        assert receiver == data["receiver"]
        assert len(options) == len(priors) == len(data["readings"]) == 2
        assert [[s["header_ns"] for s in pair] for pair in scans] == [
            [100000000, 117000000],
            [225000000, 242000000],
        ]
        archive[case] = Bundle(
            target,
            observer,
            receiver,
            run,
            sorted(
                source(run, f"lidar.{target}.{sensor}", seq, s["header_ns"], digest(s))
                for seq, pair in enumerate(scans, 1)
                for sensor, s in enumerate(pair)
            ),
            tuple(o["pose"] for o in options),
            tuple(
                project(log, target, fixed, panels, cameras[observer], options)
                for log in data["readings"]
            ),
        )
    assert len({v.receiver for v in archive.values()}) == 96
    return archive


def membership(bundle, providers):
    """An offline selection with placeholder plan and manifest IDs. No lease."""
    scope = dict(
        membership="1",
        world="simulation",
        run=bundle.run,
        owner="lab",
        clock="test",
        clock_epoch=1,
    )
    members = {
        member: dict(incarnation=1, manifest=digest({r: providers[r] for r in roles}))
        for member, roles in [
            ("car." + bundle.target, ["local"]),
            ("car." + bundle.observer, ["anchor", "relative"]),
            ("bay.circuit", ["witness"]),
        ]
    }
    return digest(
        dict(
            scope=digest(scope),
            job="observe",
            until_ns="290000000",
            plan=digest(providers),
            members=members,
            claims=[],
        )
    )


def packet(example, bundle, view, witness, shared):
    request = deepcopy(example)
    target = "car." + bundle.target
    observer = "car." + bundle.observer
    question = request["question"]
    # These identities and times are synthetic fixture assumptions. The
    # archive has no captured electrical witness or camera clock trace.
    request["now_ns"] = "275000000"
    question.update(
        target=target,
        observer=observer,
        frame="twins",
        pin=membership(bundle, question["providers"]),
        alignment=digest(["declared-hold", MEASUREMENTS, bundle.receiver, bundle.options]),
        independence=digest(["require-independent-witness", question["providers"]]),
        from_ns="95000000",
        at_ns="270000000",
        until_ns="290000000",
        raw=bundle.scans,
        roots=["local.lidar", "local.map"],
        before=[
            token for token, p in zip(POSITIONS, bundle.options, strict=True) if p is not None
        ],
    )
    seal = digest(question)
    camera = "camera." + bundle.observer
    photos = sorted(
        source(bundle.run, camera, n, 250000000 + n * 1000000, frame)
        for n, frame in enumerate(view.frames, 1)
    )
    switch = source(bundle.run, "bay.circuit", 1, 255000000, digest([observer, witness]))
    for delivery in request["deliveries"]:
        delivery["received_ns"] = "272000000"
        fact = delivery["fact"]
        fact.update(
            question=seal, sampled_ns="250000000", latest_ns="260000000", until_ns="280000000"
        )
        if fact["predicate"] == "anchor":
            fact.update(
                observer=observer,
                applies_to=observer,
                raw=photos,
                roots=[camera, "local.map", "relative.calibration", "tag.install"],
                support=view.anchor,
            )
        elif fact["predicate"] == "relative":
            fact.update(
                observer=observer,
                observed=target,
                applies_to=target,
                raw=photos,
                roots=[
                    "body.plate",
                    camera,
                    "local.lidar",
                    "local.map",
                    "relative.calibration",
                ],
                support=view.relative,
            )
        else:
            assert fact["predicate"] == "witness"
            fact.update(
                observed=observer,
                applies_to=observer,
                raw=[switch],
                roots=["cabinet", "observer.identity"]
                + (["tag.install"] if shared else [])
                + ["wire.install"],
                support=[witness],
            )
    return canonical(request)


def questions(archive):
    example = json.loads((PROTOCOL / "examples/cooperation/peer-example.json").read_bytes())
    return {
        (case, idx, station, shared): packet(example, bundle, view, bay_name, shared)
        for case, bundle in archive.items()
        for idx, view in enumerate(bundle.views)
        for station, bay_name in enumerate(BAYS)
        for shared in (False, True)
    }
