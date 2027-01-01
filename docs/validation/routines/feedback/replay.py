"""Compare four local policies on paired, discrete synthetic gripper histories."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "protocol"))
import conformance
from checks import test_routine

ROOT = Path(sys.path.pop(0)).parent

MS = 1_000_000
BASE = test_routine.EXAMPLE["program"]
REVISED = json.loads((ROOT / "examples/routines/confirmed.json").read_bytes())
MODES = ("written", "execution", "dual", "revised")
PREFIXES = []


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def cases():
    # Frozen before the revised program. A pulse affects only the indicated input frame.
    dev = dict(contact=100, fault="pulse", pulse_at=2, bias=45)
    modes = (
        "normal jam stop slack stuck free slip late no_encoder no_image contrary other".split()
    )
    faults = [(name, 0, 0) for name in modes] + [("early_noise", 2, 48), ("later_noise", 3, 42)]
    tests = [
        dict(contact=x, fault=name, pulse_at=k, bias=b)
        for x in (70, 110, 140, 210)
        for name, k, b in faults
    ]
    suite = dict(dev=dev, tests=tests)
    assert digest(suite) == "b3e56b6972d80991c71d22379dc12c1677240de9a2a245040ea0543ba25f1f22"
    return suite


class Fixture:
    """Discrete states and independent sample times. No inertial or friction model."""

    def __init__(self, case):
        self.case = case
        self.fault = case["fault"]
        self.motor = self.stage = self.shrink = 0
        self.released = None

    def advance(self, command, written):
        stop = {"jam": 0, "stop": 10}.get(self.fault, 40)
        self.motor = min(command[0], stop)
        self.shrink = 0 if self.fault == "slack" else 10 * self.motor
        self.stage = 0 if self.fault == "stuck" else command[1]
        if self.stage:
            release = {"free": 1_000_000, "slip": 1_200_000, "late": 1_700_000}
            if self.fault in release:
                self.released = written + release[self.fault]

    def contact(self, at):
        force = max(0, (self.shrink - self.case["contact"]) // 2)
        if self.stage and (force < 40 or (self.released is not None and at >= self.released)):
            return 0, 0
        return force, self.stage

    def read(self, at):
        force, carried = self.contact(at)
        if at == 4 * MS * (self.case["pulse_at"] - 1) + 900_000:
            force += self.case["bias"]
        return {
            "finger.encoder": self.motor,
            "gap.camera": 1000 - self.shrink,
            "lift.encoder": self.stage if self.fault != "no_encoder" else None,
            "pad.force": force,
            "object.camera": {"contrary": 0, "no_image": None}.get(self.fault, carried),
        }

    def target_up(self, at):
        # Scorer only. In 'other' every sensor tracks a correctly lifted decoy.
        return self.fault != "other" and self.contact(at)[1] == 25


def packet(program, name):
    run = dict(test_routine.EXAMPLE["run"], id=name)
    doc = dict(program=program, pin=digest(program), run=run, events=[])
    receive(doc)
    return doc


def receive(doc, **event):
    if event:
        doc["events"].append(event)
    line = conformance.dump(doc)
    expected = test_routine.review(line)
    assert "log" in expected, expected
    PREFIXES.append((line, expected))
    return expected["log"][-1] if event else None


def sample(doc, seq, at, values):
    return receive(
        doc,
        op="sense",
        at_ns=str(at),
        sampled_ns=str(at - 100_000),
        sample=seq,
        clear=True,
        values=values,
    )


def readings(env, action, name, prior, before, start):
    def measure(test):
        source, unit = test["source"], test["unit"]
        offsets = {"pad.force": 100_000, "object.camera": 300_000, "gap.camera": 300_000}
        at = start + MS + offsets.get(source, 0)
        value = env.read(at)[source]
        if value is None:
            return None
        raw = [[str(at), value]]
        if source in ("finger.encoder", "gap.camera", "lift.encoder"):
            raw.insert(0, [str(prior), before[source]])
            value = value - before[source]
            if source == "gap.camera":
                value = -value
        return dict(
            source=source,
            unit=unit,
            sampled_ns=str(at),
            value=value,
            proof=digest([name, source, unit, raw]),
        )

    return [measure(test) for test in action["execution"] + action["outcome"]]


def trial(case, mode, index):
    env = Fixture(case)
    name = f"{mode}.{index}"
    program = REVISED if mode == "revised" else BASE
    doc = packet(program, name) if mode in ("dual", "revised") else None
    close, height = 0, 0
    seen = []
    last = {}
    writes = 0
    for seq in range(1, 7):
        at = ((seq - 1) * 4 + 1) * MS
        prior, start = at - 100_000, at + MS
        before = env.read(prior)
        force, gap = before["pad.force"], 1000 - before["gap.camera"]
        values = [1, force, 1] + ([gap] if mode == "revised" else [])
        seen.append(values)
        call = sample(doc, seq, at, values) if doc else None
        # Independent, readable predictions, checked against every actual call.
        small_gap = mode == "revised" and gap < 160
        if force >= 90 or (small_gap and force >= 60) or writes == 5:
            assert not doc or call["op"] == "ask"
            last = call or {}
            end = "ask"
            break
        lifting = force >= 40 and not small_gap
        action = program["actions"][int(lifting)]
        close, height = (close, 25) if lifting else (min(close + 10, 40), 0)
        command = [close, height]
        if doc:
            assert call["action"] == action["name"] and call["values"] == command
            receipt = receive(
                doc, op="written", at_ns=str(start), ticket=call["ticket"], values=command
            )
            assert receipt["op"] == "wait"
        writes += 1
        env.advance(command, start)
        samples = readings(env, action, name, prior, before, start)
        seen.append([v["value"] if v else None for v in samples])
        at = start + 1_500_000
        if doc:
            last = receive(
                doc,
                op="effect",
                at_ns=str(at),
                write=receipt["write"],
                criterion=action["criterion"],
                readings=samples,
            )
            end = last["op"]
        else:
            # Ablations ignore evidence in place. Neither fabricates a passing event.
            encoder = action["execution"][0]
            valid = samples[0] and encoder["min"] <= samples[0]["value"] <= encoder["max"]
            end = (
                "ask"
                if mode == "execution" and not valid
                else ("finish" if lifting else "next")
            )
        if end != "next":
            break
    assert end in ("finish", "ask")
    return dict(
        writes=writes,
        lift_request=bool(height),
        finish=end == "finish",
        terminal=last.get("reason", end),
        execution=last.get("execution"),
        outcome=last.get("outcome"),
        up=env.target_up(at),
        retained=env.target_up(at + 400_000),
        seen=seen,
    )


def boundaries():
    # Single-frame comparisons only. Do not send writes for these isolated values.
    cases = [
        (1, f, 1, g, expected)
        for f, g, expected in (
            (39, 160, "pinch"),
            (40, 159, "pinch"),
            (40, 160, "lift"),
            (59, 159, "pinch"),
            (60, 159, "ask"),
            (60, 160, "lift"),
            (89, 160, "lift"),
            (90, 160, "ask"),
        )
    ] + [(0, 50, 1, 200, "ask"), (1, 50, 0, 200, "ask")]
    for i, (*values, expected) in enumerate(cases):
        doc = packet(REVISED, f"gate.{i}")
        reply = sample(doc, 1, MS, values)
        assert reply.get("action", reply["op"]) == expected
    return len(cases)


def summarize(rows):
    counter = Counter()
    for r in rows:
        counter.update(
            writes=r["writes"],
            lift_requests=r["lift_request"],
            finish=r["finish"],
            finish_without_target=r["finish"] and not r["up"],
            lost_after_finish=r["finish"] and r["up"] and not r["retained"],
            held_at_check=r["finish"] and r["retained"],
            held_but_asked=not r["finish"] and r["retained"],
        )
    return dict(counter, terminal=Counter(r["terminal"] for r in rows))


def main(binary):
    PREFIXES.clear()
    suite = cases()
    assert digest(BASE) == "8b176f4a42a4c796a7f45d37386ae34879226ad4902fb91cd2afe133d826a72b"
    assert digest(REVISED) == "11388e0f74fef882d14b8c9243f0e757b61a8016b0e941aa3ee429c91dbb1b7a"
    assert BASE["actions"] == REVISED["actions"]
    dev = {mode: trial(suite["dev"], mode, 0) for mode in ("dual", "revised")}
    assert dev["dual"]["execution"] == "pass" and dev["dual"]["outcome"] == "fail"
    assert dev["revised"]["finish"] and dev["revised"]["retained"]
    dev_count = len(PREFIXES)
    gates = boundaries()
    gate_count = len(PREFIXES) - dev_count
    tests = suite["tests"]
    rows = {mode: [trial(c, mode, i) for i, c in enumerate(tests, 1)] for mode in MODES}
    before, after = rows["dual"], rows["revised"]
    for mode in MODES:
        by_case = {
            (c["contact"], c["fault"]): r for c, r in zip(tests, rows[mode], strict=True)
        }
        for key, row in by_case.items():
            if key[1] in ("other", "late"):
                assert by_case[key[0], "normal"]["seen"] == row["seen"]
                assert by_case[key[0], "normal"]["retained"] and not row["retained"]
            if mode in ("dual", "revised"):
                check = {
                    "jam": ("fail", "fail"),
                    "stop": ("fail", "fail"),
                    "slack": ("pass", "fail"),
                    "stuck": ("fail", "conflict"),
                    "free": ("pass", "fail"),
                    "slip": ("pass", "conflict"),
                    "no_encoder": ("unknown", "pass"),
                    "no_image": ("pass", "unknown"),
                    "contrary": ("pass", "conflict"),
                }.get(key[1])
                if check:
                    assert not row["finish"] and (row["execution"], row["outcome"]) == check
    data, answers = zip(*PREFIXES, strict=True)
    conformance.check([binary], data, answers, timeout=30, offline=True)
    gained, lost = [], []
    for case, a, b in zip(tests, before, after, strict=True):
        old, new = (row["finish"] and row["retained"] for row in (a, b))
        if old != new:
            (gained if new else lost).append(case)
    result = dict(
        suite=digest(suite),
        baseline=digest(BASE),
        revised=digest(REVISED),
        development=dev,
        gates=gates,
        held_out=len(tests),
        totals={key: summarize(value) for key, value in rows.items()},
        gained=gained,
        lost=lost,
        prefixes=dict(
            development=dev_count,
            boundaries=gate_count,
            held_out=len(PREFIXES) - dev_count - gate_count,
            total=len(PREFIXES),
        ),
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("python3 -IB replay.py /path/to/weftlark-routine")
    main(sys.argv[1])
