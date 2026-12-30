"""Count archived returns independently. No renderer, motion or matcher is run."""

import hashlib
import math

from ..assistance.archive import MS, canonical, digest
from ..peer.projection import inverse, near, pose
from .archive import document


def distance(p, a, b, c, d):
    x, y = p[0] - a, p[1] - b
    u, v = c - a, d - b
    t = max(0, min(1, (x * u + y * v) / (u * u + v * v)))
    return math.hypot(x - t * u, y - t * v)


def pair(scans, start):
    assert [(s["side"], s["header_ns"]) for s in scans] == [
        ("front", start * MS),
        ("back", (start + 17) * MS),
    ]


class Scene:
    def __init__(self, root):
        self.room = document(root / "data/site/catalog/maps/cnc1.json")
        self.ext = document(root / "data/site/catalog/index.json")["base_from_camera"]
        self.fixture = document(root / "src/ws/scripts/field_region_lab/fixture.json")
        self.alt = document(root / "inputs/alternate.json")
        self.mask = document(root / "inputs/mask.json")
        self.tiles = document(root / "src/ws/scripts/field_tile_profile.json")
        self.mount = {k: digest([self.ext[k], self.fixture["lidar"]]) for k in "DE"}
        self.pins = {
            k: digest(["simulation.only", "cnc1", k, self.mount[k], self.alt["targets"][k]])
            for k in "DE"
        }
        self.method = digest(
            {
                k: self.mask[k]
                for k in ("tolerance", "min_support", "predicted_support", "drop_ceiling")
            }
        )

    def offer(self, name, obs, fit):
        if fit["pose"] is None:
            return "observer_pose"
        assert fit["reason"] == "agrees" and len(fit["fits"]) == 2
        assert all(r["estimate_usable"] for r in fit["fits"])
        assert fit["pose"] == fit["fits"][-1]["pose"]
        tag = self.alt["targets"][name]
        ref = self.room["tags"][tag]
        code = tag.upper() + ":" + digest([ref["binding"], ref["placement"]])[:10].upper()
        cue = obs["cue"]
        assert code in cue["codes"] and code in {
            v for frame in obs["board"]["frames"] for v in frame["decoded"]
        }
        assert cue["camera"] and all(
            near(p, pose(fit["pose"], self.ext[name])) for p in cue["camera"]
        )
        fixture = self.fixture["movement"]
        dock = pose(inverse(self.room["site_from_region"]), fixture["stops"]["cnc1"]["dock"])
        assert near(cue["pose"], dock, 0.12, 0.07)
        line_start = pose(cue["pose"], self.ext["C"])
        assert (
            distance(fit["pose"], *line_start[:2], *ref["region_from_tag"][:2])
            <= fixture["body_disc_m"]
        )
        return "offer"

    def removals(self, body, scan):
        """Clip each archived ray to the rectangle in the estimated local C frame."""
        local = inverse(body)
        h = pose(local, self.fixture["lidar"][scan["side"]])
        half = [x / 2 for x in self.fixture["movement"]["footprint_m"]]
        expected, omit = 0, []
        for i, p in enumerate(scan["points"]):
            x, y, _ = pose(local, p)
            ray = [x - h[0], y - h[1]]
            enter, leave = 0, math.inf
            for a, delta, size in zip(h[:2], ray, half, strict=True):
                if not delta:
                    if abs(a) > size:
                        leave = -1
                    continue
                t1, t2 = (-size - a) / delta, (size - a) / delta
                enter, leave = max(enter, min(t1, t2)), min(leave, max(t1, t2))
            if enter <= leave:
                expected += 1
                if abs(1 - enter) * math.hypot(*ray) <= self.mask["tolerance"]:
                    omit.append(i)
        minimum = self.mask["min_support"]
        if expected < minimum:
            omit = []
        ok = expected < minimum or (
            max(minimum, self.mask["predicted_support"] * expected)
            <= len(omit)
            <= self.mask["drop_ceiling"] * len(scan["points"])
        )
        return dict(omit=omit, expected=expected, ok=ok, total=len(scan["points"]))

    def fit(self, packets, record):
        """Rebuild the window and inlier denominator around the saved pose."""
        tiles, rules = self.tiles, self.fixture["matcher"]
        a, b, c, d = self.room["bounds"]
        pad = self.room["overlap_m"]
        radius = (tiles["translation_steps"] + 2) * tiles["pitch_m"] + tiles["kernel_m"]
        arc = 2 * math.sin((tiles["yaw_steps"] + 1) * tiles["yaw_step_rad"] / 2)
        e = rules["inlier_m"]
        boxes = [
            (min(x, u) - e, min(y, v) - e, max(x, u) + e, max(y, v) + e, (x, y, u, v))
            for x, y, u, v in self.room["segments"]
        ]
        assert len(record["fits"]) in (1, 2)
        for idx, fit in enumerate(record["fits"]):
            prior = fit["prior"]
            if idx:
                assert prior == record["fits"][0]["pose"]
            sha = hashlib.sha256()
            for scan, hit in zip(packets[idx], fit["hits"], strict=True):
                raw = scan["points"]
                assert hit["sensor"] == digest(scan) and hit["original"] == len(raw)
                reply = hit["reply"]
                assert reply["timing"] == "TIM-01 BLOCKED" and not reply["publishable"]
                base = reply["subgrid_pose"] or reply["pose"] or prior
                points, inside = [], 0
                for p in raw:
                    rho = math.hypot(*p[:2])
                    x, y, _ = pose(prior, p)
                    if (
                        rho > rules["range_gate_m"]
                        or radius + arc * rho > min(x - a, y - b, c - x, d - y) + pad
                    ):
                        continue
                    points.append(p)
                    x, y, _ = pose(base, p)
                    inside += any(
                        left <= x <= right and low <= y <= high and distance((x, y), *line) <= e
                        for left, low, right, high, line in boxes
                    )
                frame = dict(
                    header_ns=scan["header_ns"],
                    side=scan["side"],
                    prediction=prior,
                    points=points,
                    index_id=fit["index_id"],
                )
                assert hit["count"] == len(points) and hit["input"] == digest(frame)
                assert hit["inliers"] == inside
                sha.update(canonical(frame) + b"\n")
            assert fit["input_sha256"] == sha.hexdigest()
