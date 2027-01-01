"""Offline timing perturbations of the fixed optical catch. No deployment or learning."""

import argparse
from collections import Counter, deque
import json
from pathlib import Path

from weftlark.lock import Archive, canonical

from . import bench, plan
from .mujoco_plant import Plant
from .policy import Catch, Program, MS, WINDOW

# label, compute milliseconds, transport milliseconds, program delay, consecutive
CASES = [(f"compute_{ms}", ms, 0, 100, 2) for ms in (0, 60, 96, 98, 100, 120)]
CASES += [(f"transport_{ms}", 0, ms, 100, 2) for ms in (60, 98, 120)]
CASES += [(f"split_{t}_{c}", c, t, 100, 2) for t, c in ((60, 38), (60, 40), (98, 2))]
CASES += [(f"early_{ms}", 0, 0, 100 - ms, 2) for ms in (20, 30)]
CASES += [("single_frame", 0, 0, 100, 1)]
COUNTERFACTUAL = [(f"counterfactual_{ms}", 100, 0, 100 + ms, 2) for ms in (2, 6, 10, 20)]


class TimedCatch(Catch):
    def __init__(self, program, compute):
        super().__init__(program)
        self.compute = compute * MS
        self.first_received = self.trigger_received = None
        self.scheduled_ready = self.ready = None

    def step(self, now, reading):
        # Keep the original receipt timeout. Process the edge at its source
        # timestamp, then let the unmodified skill dispatch on the real tick.
        # Every tested program has a positive gap after the last required frame.
        if self.trigger is None:
            if now >= WINDOW or reading is None:
                return super().step(now, reading)
            previous = self.first
            outcome = super().step(reading.sampled_ns, reading)
            if self.first != previous:
                self.first_received = now
            if self.trigger is None:
                return outcome
            if outcome is not None or self.start <= self.trigger:
                raise ValueError("timing fixture requires a future action")
            self.trigger_received = now
            self.scheduled_ready = now + self.compute
        if now < self.scheduled_ready:
            return None
        if self.ready is None:
            self.ready = now
        return super().step(now, None)


class Perturbed(bench.Experiment):
    def __init__(self, plant, scene, program, compute, transport):
        super().__init__(plant, scene, program)
        self.skill = TimedCatch(program, compute)
        self.transport = transport * MS
        self.pending = deque()
        self.samples = []

    def sense(self, now):
        reading = super().sense(now)
        if reading is not None:
            self.pending.append((now + self.transport, reading))
        if self.pending and self.pending[0][0] <= now:
            _, reading = self.pending.popleft()
            self.samples.append([reading.sampled_ns, now, reading.values[0]])
            return reading
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory under weftlark/build")
    args = parser.parse_args()
    build = (Path.cwd() / "build").resolve()
    out = args.out.resolve()
    if build not in out.parents or out.exists():
        parser.error("--out must be a new directory under the workspace build directory")
    out.mkdir(parents=True)
    archive = Archive(out / "objects")
    # Single-process fixture. Keep the historical benchmark source and its
    # archived evidence unchanged, binding each perturbation to its own revision.
    original_behavior, original_config = bench.behavior, bench.configuration
    source = Path(__file__).read_bytes() + Path(bench.policy.__file__).read_bytes()

    def behavior(program):
        return original_behavior(program) | {"skill": source}

    def configuration():
        return original_config() | {"revision": "reaction." + label.replace("_", ".")}

    bench.behavior, bench.configuration = behavior, configuration
    summaries = {}
    late_scenes = set()
    try:
        with (out / "episodes.jsonl").open("x") as rows:
            for variant in CASES + COUNTERFACTUAL:
                label, compute, transport, delay, consecutive = variant
                totals = Counter()
                clearances = []
                indices = sorted(late_scenes) if variant in COUNTERFACTUAL else range(len(plan.REGULAR))
                for index in indices:
                    scene = plan.REGULAR[index]
                    program = Program(205, delay, consecutive)
                    trial = Perturbed(Plant(scene), scene, program, compute, transport)
                    result = trial.execute(archive, f"{label}.{index}")
                    skill = trial.skill
                    commits = [e["now"] for e in trial.events if e["op"] == "commit"]
                    first_commit = commits[0] if commits else None
                    if first_commit is not None:
                        assert skill.ready is not None and first_commit >= skill.ready
                        assert first_commit == skill.start
                    if skill.trigger_received is not None:
                        assert skill.scheduled_ready == skill.trigger_received + compute * MS
                        assert skill.trigger_received == skill.trigger + transport * MS
                    if label == "compute_100" and "late_trigger" in result["requests"]:
                        late_scenes.add(index)
                    timing = dict(first_sample_ns=skill.first, trigger_sample_ns=skill.trigger,
                                  first_received_ns=skill.first_received,
                                  trigger_received_ns=skill.trigger_received,
                                  scheduled_ready_ns=skill.scheduled_ready, ready_ns=skill.ready,
                                  first_commit_ns=first_commit)
                    evidence = dict(result=result, samples=trial.samples, timing=timing,
                                    events=trial.events, truth=trial.trajectory,
                                    checks=trial.witness.window, ledges=trial.ledges,
                                    initial=trial.witness.initial, final=trial.final,
                                    diagnostics=trial.attention, barriers=trial.barriers)
                    key = archive.put(canonical(evidence))
                    acceptable = plan.acceptable(result)
                    rows.write(json.dumps(dict(variant=label, index=index, evidence=key,
                                               result=result, timing=timing, acceptable=acceptable),
                                          separators=(",", ":")) + "\n")
                    totals["scenes"] += 1
                    totals["physical_held"] += bool(result["truth"])
                    totals["independent_success"] += result["grade"] == "success"
                    totals["plan_acceptable"] += acceptable
                    totals["failed"] += result["grade"] == "failure"
                    totals["unknown"] += result["grade"] == "unknown"
                    totals["false_release"] += bool(result["false_release"])
                    totals["dispatches"] += result["dispatches"]
                    totals["receipts"] += result["receipts"]
                    totals["attention"] += result["attention"]
                    totals["reads"] += result["reads"]
                    if result["clearance_mm"] is not None:
                        clearances.append(result["clearance_mm"])
                summaries[label] = dict(totals, min_clearance_mm=min(clearances, default=None))
    finally:
        bench.behavior, bench.configuration = original_behavior, original_config
    summary = {
        "scope": "MuJoCo synthetic, 12 fixed regular scenes; independent witness and offline truth",
        "timing": "compute begins on receipt of required frame; original first-sample deadline retained",
        "transport": "entire sensor stream queued with original sample timestamps",
        "early": "new program delays advance start; same five positions and 2 ms spacing",
        "counterfactual": "new programs on compute_100 late scenes with the same 100 ms computation and new deadlines",
        "engine": {"name": Plant.name, "version": Plant.version},
        "path": "original bench.Run and Rust write arbiter; no Rust learning or promotion",
        "limits": "ideal kinematics, deterministic optical rays, no real sensor or compute latency",
        "approved": False, "variants": summaries,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
