"""Post-hoc feedback diagnostic on the existing 256 controls. No training or rescoring.

Run after the frozen benchmark with
    python3 -B examples/grove_lab/drift.py "$ROOT"
The only output file is ROOT/drift.json. Indexes refer to control.index, starting at 0.
"""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path

from bench import digest, feedback, load_rows, phase, save, verify, verify_version

# The original three diagnostics use the same frozen programs. The express C
# follow-up was requested after those replays, without changing the first three.
MODELS = {"v1": "3d3fad6d11e1a472a25d3ec481e3a37b3267d9bc9a6bd3a06ddb8eabb05a7a62",
          "v2": "b4200c30b408c48334aabdbab3d6e414e8e9225205cb23da130b89557feeef09"}
RULES = {"unchanged": (1, 0, False), "two_free": (2, 0, False),
         "delay_C": (1, 2, False), "express_C": (1, 0, True)}
LANES = "ABC"


def times(observation, free_ticks, delay_c, express_c):
    """A single cell is reported in all groups. Only physical access to the dock varies."""
    result = []
    for a in LANES:
        lane = observation["lanes"][a]
        if a == "C" and express_c:
            result.append(lane["distance"])
            continue
        # C must first wait through ticks d,d+1 in delay_C. Reservations still apply.
        first = lane["distance"] + (delay_c if a == "C" else 0)
        tape = "".join(map(str, lane["reserved"])) + "0" * free_ticks
        result.append(tape.index("0" * free_ticks, first - 1) + free_ticks)
    return result


def winner(ticks):
    return LANES[ticks.index(min(ticks))]


def run(source, name, args):
    return [value for value, _ in phase(source, name, args)]


def decisions(source, controls, original):
    # One frozen proposal per visible origin, shared literally across all replays.
    states = run(source, "summarize", [[x["observation"]] for x in controls])
    proposals = run(source, "decide", [[state] for state in states])
    for state, proposal, old in zip(states, proposals, original, strict=True):
        if state != old["state"] or any(proposal[k] != old[k] for k in ("action", "doubt")):
            raise ValueError("control prediction does not match the frozen benchmark")
        if proposal["action"] is None:
            raise ValueError("expected an actual proposal for each frozen control")
    return states, proposals


def evaluate(source, controls, states, proposals, outcomes):
    # Selected feedback alone is available in a normal dispatch.
    selected = run(source, "review", [[s, feedback(p["action"], t)]
                                      for s, p, t in zip(states, proposals, outcomes, strict=True)])
    # A separate process replays all three routes from reset for diagnosis only.
    replay = run(source, "review", [[s, feedback(a, t)]
                                    for s, t in zip(states, outcomes, strict=True) for a in LANES])
    counts = Counter()
    examples = {}
    records = []
    for i, (x, p, t, post) in enumerate(zip(controls, proposals, outcomes, selected, strict=True)):
        before = x["times"]
        a, pre = p["action"], p["doubt"]
        j = LANES.index(a)
        flags = replay[3*i:3*i+3]
        if flags[j] != post:
            raise ValueError("inconsistent review of the selected route")
        any_post = any(flags)
        flip = winner(t) != winner(before)
        wrong = a != winner(t)
        selected_change = before[j] != t[j]
        changed = before != t
        counts.update(n=1, correct=int(not wrong), wrong=int(wrong), target_flip=int(flip),
                      selected_time_changed=int(selected_change), any_time_changed=int(changed),
                      only_unselected_time_changed=int(changed and not selected_change),
                      all_feedback_identical=int(not changed), replay_flags=sum(flags),
                      replay_trials=3, replay_only=int(any_post and not post),
                      selected_false_alarm=int(post and not selected_change),
                      selected_missed_change=int(not post and selected_change),
                      replay_false_alarm=int(any_post and not changed),
                      replay_missed_change=int(not any_post and changed))
        for stage, flag in (("pre", pre), ("selected", post), ("replay_any", any_post)):
            counts[stage] += flag
            counts[stage + "_on_flip"] += flag and flip
            counts[stage + "_on_correct"] += flag and not wrong
            counts[stage + "_on_wrong"] += flag and wrong
        record = dict(index=x["index"], original=before, actual=t, action=a, pre=pre,
                      selected=post, replay=flags)
        records.append(record)
        for name, match in (("wrong", wrong), ("wrong_unseen", wrong and not post),
                            ("correct_but_flagged", post and not wrong),
                            ("unseen_on_selected", changed and not selected_change),
                            ("unchanged_feedback", not changed)):
            if match:
                examples.setdefault(name, record)
    return dict(counts=counts, examples=examples, records_id=digest(records))


def diagnostic(root):
    suite = verify(root / "sealed")
    rows = load_rows(root / "sealed" / "holdout.jsonl")
    indices = [i for i, x in enumerate(rows) if x["group"] == "control"]
    controls = [rows[i] for i in indices]
    if ([x["index"] for x in controls] != list(range(256))
            or any(x["k"] != 1 or x["observation"]["cargo"]["cells"] != 1 for x in controls)):
        raise ValueError("unexpected controls")
    observations = [x["observation"] for x in controls]
    outcomes = {name: [times(o, *params) for o in observations] for name, params in RULES.items()}
    # Compare private dynamics only. No changed-group observation goes into a model.
    known = {(x["group"], x["index"]): x for x in rows if x["group"] in ("control", "changed")}
    for i, o in enumerate(observations):
        peer = known["changed", i]
        if (o["lanes"] != peer["observation"]["lanes"]
                or outcomes["unchanged"][i] != controls[i]["times"]
                or outcomes["two_free"][i] != peer["times"]):
            raise ValueError("paired timing mismatch")
    result = dict(kind="post_hoc_only", source_group="control", n=len(controls), suite=suite,
                  script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  observations_id=digest(observations), routes=LANES,
                  follow_up="express_C",
                  rules={k: dict(free_ticks=t, extra_wait_before_C=d, bypass_reservations_C=b)
                         for k, (t, d, b) in RULES.items()},
                  models={})
    for version, expected in MODELS.items():
        lock = verify_version(root, version)
        raw = (root / version / "model.py").read_bytes()
        if sha256(raw).hexdigest() != expected:
            raise ValueError("unexpected candidate")
        source = raw.decode("utf-8")
        old = load_rows(root / version / "predictions.jsonl")
        states, proposals = decisions(source, controls, [old[i] for i in indices])
        groups = {name: evaluate(source, controls, states, proposals, ticks)
                  for name, ticks in outcomes.items()}
        result["models"][version] = dict(lock=lock, source_sha256=expected, groups=groups)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root
    report = diagnostic(root)
    save(root / "drift.json", report)
    print("post_hoc_only", report["n"], digest(report))
