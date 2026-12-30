"""Run at the framework root with python3 -B -m docs.validation.inquiry.replay."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

from ..peer.projection import canonical, sha
from .order import fairness, rank, ring, subsets
from .projection import port, project
from .ring import audit
from .views import INDEX, timing, views


def lines(objects):
    return b"".join(canonical(obj) + b"\n" for obj in objects)


class Comparison:
    def __init__(self, exe):
        self.exe = exe
        self.inputs = hashlib.sha256()
        self.outputs = hashlib.sha256()
        self.counts = Counter()

    def review(self, name, cases, members=None):
        questions, expected = zip(*cases, strict=True)
        requests = [canonical(q) for q in questions]
        self.check(name, b"\n".join(requests) + b"\n", expected)
        self.counts["batches"] += len(questions)
        self.counts["questions"] += sum(len(q["plan"]["questions"]) for q in questions)
        if members is not None:
            # Same records again, this time as one continuous history.
            history = dict(error=None, batches=len(questions), held={}, members=members)
            self.check(name, b"[" + b",".join(requests) + b"]\n", [history], "--series")
            self.counts["series"] += 1

    def check(self, name, data, expected, *args):
        raw = subprocess.check_output([self.exe, *args], input=data, timeout=120)
        replies = raw.splitlines()
        for i, (line, ref) in enumerate(zip(replies, expected, strict=True), 1):
            observed = json.loads(line)
            normalized = canonical(observed)
            if normalized != canonical(ref):
                keys = sorted(
                    k for k in observed.keys() | ref.keys() if observed.get(k) != ref.get(k)
                )
                raise ValueError(f"unexpected {name} {args} reply {i} in {keys}")
            self.outputs.update(normalized + b"\n")
        self.inputs.update(data)

    def summary(self):
        return dict(
            **self.counts,
            inputs_sha256=self.inputs.hexdigest(),
            outputs_sha256=self.outputs.hexdigest(),
        )


def observations(check, scenes, measurements, save):
    groups = {"geometry": [], "timing": []}
    examples = []
    for i, case in enumerate(sorted(scenes)):
        for name, images in sorted(scenes[case].items()):
            owners = (0,) if name == "clear" else (0, 1)
            a = groups["geometry"]
            trial = project(
                f"g.{len(a)}", 1, {0: owners}, [0], 1, exposures={0: (images, None)}
            )
            a.append(trial)
            if case == "23040-cnc2" and name in {"duplicate", "screen"}:
                examples.append(
                    dict(
                        case=case,
                        condition=name,
                        photos={k: v["raw"] for k, v in images.items()},
                        packet=trial[0],
                        reply=trial[1],
                    )
                )
        for j, arm in enumerate(("staggered", "parallel")):
            images = scenes[case]["screen"]
            row = measurements[case, arm]
            trial = project(f"t.{i}.{j}", 1, {0: (0, 1)}, [0], 1, exposures={0: (images, row)})
            groups["timing"].append(trial)
    assert len(examples) == 2 and examples[0]["photos"] == examples[1]["photos"]
    outputs = {}
    for name, cases in groups.items():
        check.review(name, cases)
        outputs[name] = Counter(ref["questions"]["Q0"]["seen"] for _, ref in cases)
    if save:
        (save / "paired.jsonl").write_bytes(lines(examples))
    return outputs


def channel_cases(check, scenes, samples):
    tests, results = [], {}
    for index, (name, trace) in enumerate(sorted(samples.items())):
        exposures = {i: (scenes[c]["screen"], None) for i, c in enumerate(trace["cases"])}
        packet, ref = project(
            f"c.{index}",
            1,
            ring(128),
            rank(128),
            2,
            local=name.endswith("owner_first"),
            loss=trace["loss"],
            exposures=exposures,
        )
        for i, job in enumerate(trace["replies"]):
            q = ref["questions"][f"Q{i}"]
            assert (job["outcome"] == "seen") == (q["seen"] == "pass")
            assert q["slot"] == (job["attempt"] + 1 if job["attempt"] is not None else None)
        assert set(ref["slots"][-1]["held"]) == {port(p) for p in trace["claims"]}
        stats = ref["metrics"].copy()
        stats["missed"] = sum(stats.pop("misses").values())
        stats["held"] = len(trace["claims"])
        results[name] = stats
        tests.append((packet, ref))
    check.review("channels", tests)
    return results


def compare_fairness(check, details):
    n = 127
    for policy in ("fixed", "rotate"):
        for slots in (2, 3):
            key = f"{policy}.{slots}"
            members = {
                port(d["member"]): dict(
                    requests=n,
                    started=d["started"],
                    missed=d["missed"],
                    seen=0,
                    unique=0,
                    max_wait=d["max_wait"],
                    max_unserved_slots=d["max_unserved_slots"],
                    partial=d["partial"],
                    max_miss_run=d["longest_miss_streak"],
                )
                for d in details
                if (d["size"], d["policy"], d["slots"]) == (n, policy, slots)
            }
            assert len(members) == n
            check.review(
                key,
                (
                    project(key, i + 1, ring(n), rank(n, i if policy == "rotate" else 0), slots)
                    for i in range(n)
                ),
                members,
            )


def main():
    if not __debug__:
        raise SystemExit("This replay requires assertions. Disable -O and PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("inquiry", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    root = args.archive
    scenes, geometry = views(root)
    measurements, times = timing(root, scenes)
    rollup, samples = audit(root, scenes, measurements)
    counts, details = fairness(root)
    topology = subsets(root)
    member_data = lines(details)
    counts["members_sha256"] = sha(member_data)
    if args.save:
        args.save.mkdir()
        (args.save / "members.jsonl").write_bytes(member_data)
    check = Comparison(args.inquiry.resolve())
    grades = observations(check, scenes, measurements, args.save)
    channels = channel_cases(check, scenes, samples)
    compare_fairness(check, details)
    report = dict(
        archive_sha256=INDEX,
        views=geometry,
        time=times,
        ring=rollup,
        fairness=counts,
        subsets=topology,
        comparison=check.summary(),
        projected_seen=grades,
        projected_channels=channels,
    )
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
