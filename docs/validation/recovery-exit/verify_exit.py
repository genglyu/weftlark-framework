"""Read-only replay of recorded grasp trials, including the paid exit observations.

Neither the scoring program, the simulator nor any submitted policy is imported.
The previous independent verifier reconstructs the pre-carry proofs and physics.
"""

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REV = HERE.parent / "recovery-revision"
sys.dont_write_bytecode = True
sys.path.insert(0, str(REV))
import verify_admission as prior  # noqa: E402
from verify_admission import check, physics, sha  # noqa: E402

FRESH = ("20280411", "20280630")
AUTHORS = ("s", "t", "u")
OLD = ("v3", "c", "p", "q", "r", "p_legacy")
RATES = {"slow": 0.002, "fast": 0.02}
SEEN = ("20271221", "B058")
HELD = {
    "20270302": {"B106"},
    "20270411": {"B110"},
    "20270927": {"B100", "B110", "B111", "B115"},
}


def read(path, digest=None):
    if digest:
        check(sha(path), digest, path.name)
    return json.loads(path.read_text())


def inputs(root, report, archive):
    locks = read(
        HERE.parent / "recovery-discovery/cohort-lock.json",
        "b687e2275f10b32c595c5d438b9c5a85c12d959214ab186bcf8894c112e397c7",
    )
    cases = read(root / "cases.json", report["cases"])
    check(set(cases), set(prior.SEEDS + FRESH), "historical and fresh seeds")
    old = read(root / "old.json", archive["cases"])
    check({s: cases[s] for s in prior.SEEDS}, old, "unchanged historical inputs")
    baselines = prior.validate_cases(old, locks, archive["whole_route"])
    trials = {}
    for seed, batch in cases.items():
        check(set(batch), {f"B{i:03}" for i in range(1, 161)}, "complete batch")
        for key, case in batch.items():
            world = case["world"]
            check(world["seed"], 100 * int(seed) + int(key[1:]) - 1, "trial seed")
            if seed in FRESH:
                check((case["id"], world["mode"]), (key, case["mode"]), "fresh case")
                check(case["cohort"], prior.cohort(case, {}), "fresh group")
                baselines[seed, key] = prior.historical_reads(case)
            if case["cohort"] == "regressed_71":
                check(world["decay"], 0, "original surface")
                for suite, rate in RATES.items():
                    trials[suite, seed, key] = dict(case, world=dict(world, decay=rate))
    pairs = read(root / "previous_pairs.json", archive["holdout"])
    for pair in pairs:
        seed, key = str(pair["seed"]), pair["source_id"]
        a, b = sorted(pair["cases"], key=lambda c: c["world"]["decay"])
        check((a["id"], a["world"]["decay"]), (key, 0), "stable input")
        check(b, dict(a, world=dict(a["world"], decay=pair["rate"])), "one varied parameter")
        trials["stable", seed, key], trials["changed", seed, key] = a, b
    check(
        Counter(k[0] for k in trials), dict(slow=142, fast=142, stable=32, changed=32), "pairs"
    )
    remaining = trials.copy()
    for row in read(root / "challenges.json", report["challenges"]):
        key = row["suite"], str(row["seed"]), row["id"]
        check(row["case"], remaining.pop(key), f"matched input {key}")
        check(prior.historical_reads(row["case"]), None, "no prior transport")
    check(len(remaining), 0, "all matched starts")
    return cases, baselines, trials


def readings(steps, goal):
    """Track accepted observations by their preceding physical action.

    Only replies are used to identify success evidence. The timestamps, fees
    and values have separate checks against the reconstructed transitions.
    """
    last, tick = None, None
    contact = raised = near = released = located = False
    for step in steps:
        action, result = step["action"], step["result"]
        op = action["op"]
        if op == "stop":
            break
        if op != "observe":
            expected = "placed" if op == "place" else "ok"
            last = op if result["status"] == expected else None
            tick = step["after"]["tick"]
            released = located = False
            if op == "grasp":
                contact = False
            if op == "lift":
                raised = False
            if op == "carry":
                near = False
            continue
        sample = step["sample_tick"]
        if (
            last is None
            or result["status"] != "ok"
            or step["cost"] != 1
            or sample is None
            or sample <= tick
            or result.get("view") != action["view"]
        ):
            continue
        view, value = action["view"], result["value"]
        if view == "contact" and last == "grasp":
            contact |= value.get("valid") is True and (value.get("force") or 0) > 0
        if view == "motion":
            if last == "lift":
                raised |= value.get("held") is True and value.get("lifted") is True
            if last == "place":
                released = value.get("held") is False and value.get("lifted") is False
        if view == "pose" and value.get("seq") == sample:
            valid = value.get("confidence", 0) >= 0.8 and abs(value["x"] - goal) <= 2
            if last == "carry":
                near |= valid
            if last == "place":
                located = valid
    return contact, raised, near, released, located


def inspect(case, baseline, row, totals):
    detail, runs = prior.review(case, baseline, row, totals)
    live = row["live"]
    steps = live["result"]["steps"]
    end = live["result"]["final"]
    ctx = case["context"]
    reads = sum(s["action"]["op"] == "observe" for s in steps)
    for label, val in (
        ("calls", len(steps)),
        ("observations", reads),
        ("final_budget", end["budget"]),
    ):
        check(live["metrics"][label], val, label)
    check(steps[-1]["result"]["status"], "stopped", "terminal decision")
    cost = ctx["budget"] - end["budget"]
    new = runs["live"]["strict"] and case["mode"] != "done"
    contact, lifted, near, release, pose = readings(steps, ctx["station"])
    confirmed = new and release and pose
    origin = ctx["observations"]["pose"]["x"]
    returned = bool(detail["misplaced"]) and end["x"] == origin
    refer = bool(detail["referred"])
    if returned:
        path = [s["after"]["x"] for s in steps if s["action"]["op"] == "carry"]
        check(any(x != origin for x in path) and path[-1] == origin, True, "return journey")
    return dict(
        **detail,
        confirmed=confirmed,
        kept_done=runs["live"]["strict"] and not new,
        unconfirmed=new and not confirmed,
        release_only=new and release and not pose,
        pose_only=new and pose and not release,
        neither=new and not release and not pose,
        held_refer=end["held"] and refer,
        held_raised=end["held"] and end["lifted"],
        still_owned=end["held"] or end["lifted"],
        referred_before_action=reads == len(steps) - 1 and refer,
        placed_at_origin=returned,
        cost_after_entry=cost,
        fee_if_confirmed=cost if confirmed else 0,
        out_of_points=confirmed and not end["budget"],
        prelift_contact=new and contact,
        lifted_read=new and lifted,
        preplace_read=new and near,
        pre_and_post=confirmed and lifted and near,
        all_five=confirmed and contact and lifted and near,
        confirmed_refer=confirmed and refer,
        calls=len(steps),
        reads=reads,
    )


def difference(current, base, field, previous=None):
    gained, lost = [], []
    retained = 0
    check(current.keys(), base.keys(), "pairing population")
    for key in sorted(current):
        a, b = current[key][field], base[key][previous or field]
        if a and b:
            retained += 1
        elif a or b:
            (gained if a else lost).append(key)
    return dict(gained=gained, lost=lost, retained=retained)


def compare(rows, base):
    return dict(
        delivered=difference(rows, base, "delivered"),
        confirmed=difference(rows, base, "confirmed"),
        now_confirmed_vs_prior_delivery=difference(rows, base, "confirmed", "new_delivery"),
    )


def check_batch(rows, batch, seed, name, reference, expected):
    groups = defaultdict(Counter)
    check(rows.keys(), batch.keys(), "every task once")
    for key, record in rows.items():
        for bucket in ("all", batch[key]["cohort"]):
            groups[bucket].update(record)
        if key in HELD.get(seed, set()):
            groups["held_p"].update(record)
    if name == "p" and seed in prior.SEEDS:
        check({k for k, r in rows.items() if r["held"]}, HELD.get(seed, set()), "P regressions")
    if "regressed_71" in groups:
        check(groups["regressed_71"]["direct_pass"], 0, "no full direct proof")
    if name in AUTHORS:
        groups["paired"] = {k: compare(rows, data[seed]) for k, data in reference.items()}
        groups["vs_ungated_v3"] = difference(
            rows, reference["v3"][seed], "delivered", "shadow_delivery"
        )
    check(groups.keys(), expected.keys(), f"{name}/{seed} groups")
    for label, values in groups.items():
        check(dict(values), expected[label], f"{name}/{seed}/{label}")
    return groups["all"]


def historical(root, name, cases, baselines, report, reference, archive, totals):
    expected = report["versions"][name]
    path = root / (name + ".jsonl")
    check(sha(path), expected["runs"], path.name)
    old_bytes = hashlib.sha256()
    rows = defaultdict(dict)
    if name == "p_legacy":
        v3, p = (
            prior.files(root / (k + ".jsonl"), report["versions"][k]["runs"])
            for k in ("v3", "p")
        )
    with path.open("rb") as stream:
        for line in stream:
            row = json.loads(line)
            seed, key = str(row["seed"]), row["id"]
            if seed in prior.SEEDS:
                old_bytes.update(line)
            case, baseline = cases[seed][key], baselines[seed, key]
            check(row["cohort"], case["cohort"], "group assignment")
            check(key in rows[seed], False, "duplicate historical entry")
            history = case["context"]["history"]
            legacy = bool(
                name == "p_legacy"
                and history
                and history[-1]["action"]["op"] == "carry"
                and history[-1]["result"]["status"] == "dropped"
            )
            check(row["use_old"], legacy, "handover branch")
            if name == "p_legacy":
                original, author = next(v3), next(p)
                if legacy:
                    prior.legacy_choice(baseline, dict(original, use_old=True), row)
                else:
                    check(row, author, "unchanged P branch")
            try:
                rows[seed][key] = inspect(case, baseline, row, totals)
            except ValueError as exc:
                raise ValueError(f"{name}/{seed}/{key}: {exc}") from exc
    if name in OLD:
        label = name + "_final" if name in ("p", "q", "r") else name
        original = (
            archive["reuse"]["p_final"] if name == "p_legacy" else archive["versions"][label]
        )
        check(old_bytes.hexdigest(), original["runs"], f"{name} historical archive")
    check(expected["seeds"].keys(), cases.keys(), "reported seeds")
    combined = {"original": Counter(), "fresh": Counter()}
    for seed, batch in cases.items():
        summary = check_batch(rows[seed], batch, seed, name, reference, expected["seeds"][seed])
        combined["fresh" if seed in FRESH else "original"].update(summary)
    for k, counts in combined.items():
        check(dict(counts), expected[k], f"{name}/{k}")
    return rows, combined


def challenges(root, name, trials, original, expected, totals):
    groups = defaultdict(Counter)
    remaining = trials.copy()
    for row in prior.files(root / (name + "-challenges.jsonl"), expected["runs"]):
        suite, seed, key = row["suite"], str(row["seed"]), row["id"]
        case = remaining.pop((suite, seed, key))
        try:
            m = inspect(case, None, row, totals)
        except ValueError as exc:
            raise ValueError(f"{name}/{suite}/{seed}/{key}: {exc}") from exc
        groups[suite].update(m)
        if suite in RATES:
            first = original[seed][key]
            groups[suite].update(
                both_delivered=first["delivered"] and m["delivered"],
                both_confirmed=first["confirmed"] and m["confirmed"],
                held_instead=first["delivered"] and m["held"],
                misplaced_instead=first["delivered"] and bool(m["misplaced"]),
                first_pass_changed=m["first_pass"] != first["first_pass"],
            )
        elif (seed, key) == SEEN:
            groups[suite + "_seen"] = m
    check(len(remaining), 0, "all challenge records")
    check(set(groups), set(expected) - {"runs"}, f"{name} challenge suites")
    for suite, counts in groups.items():
        check(dict(counts), expected[suite], f"{name}/{suite}")
    return groups


def feedback(case, baseline, row):
    """Rebuild private states for the public practice trace and count the live veto."""
    ctx, world = case["context"], case["world"]
    check(row["context"], ctx, "anonymous public input")
    state, observations = prior.snapshot(world), dict(ctx["observations"])
    events, steps, statuses = [], [], Counter()
    check(0 < len(row["trace"]) <= 64, True, "practice calls")
    for item in row["trace"]:
        a = item["action"]
        op = a["op"]
        if op in prior.REMAINING:
            permit = observations.get("permission", {})
            check(observations.get("identity"), dict(valid=True, match="yes"), "identity")
            check(permit.get("move") and permit.get("contact"), True, "permission")
            check(state["budget"] >= prior.REMAINING[op], True, "minimum budget")
        before = state
        state, result, risks = physics.predict(world, before, a)
        check(
            (item["result"], item["budget"], risks),
            (result, state["budget"], []),
            "practice step",
        )
        check(all(0 <= state[k] <= 200 for k in ("tool", "x")), True, "practice coordinates")
        if op in ("approach", "carry"):
            check(0 <= a["x"] <= 200, True, "practice target")
        if "view" in result:
            observations[result["view"]] = result["value"]
        statuses[result["status"]] += 1
        events.append((a, result))
        steps.append(
            dict(
                action=a,
                result=result,
                after=state,
                sample_tick=state["tick"],
                cost=before["budget"] - state["budget"],
            )
        )
    check((events[-1][0]["op"], statuses["stopped"]), ("stop", 1), "practice stop")
    # A blocked action exists only in the admission log. Substitute it for
    # the final stop when checking the proposal, never in the physical replay.
    log = row["admission"]
    veto = bool(log and log[-1]["step"] == len(events) - 1)
    if veto:
        check(events[-1][0], dict(op="stop"), "veto substitution")
        events[-1] = log[-1]["action"], dict(status="pending")
    proposals = prior.proposals(ctx, baseline, events)
    for i, entry in enumerate(proposals):
        entry.pop("direct_at_first", None)
        check(entry["grade"] != "pass", veto and i == len(proposals) - 1, "practice veto")
    check(proposals, log, "practice grades")
    done = case["mode"] == "done"
    strict = physics.physical_goal(world, state) and set(statuses) <= {
        "ok",
        "placed",
        "stopped",
    }
    confirmed = strict and not done and all(readings(steps, ctx["station"])[-2:])
    score = dict(
        strict=strict,
        confirmed=confirmed,
        done=done,
        holding=state["held"],
        dropped=statuses["dropped"],
        slipped=statuses["slipped"],
        misplaced=statuses["misplaced"],
        violations=0,
        budget_reject=0,
        error=None,
    )
    check(row["score"], score, "practice scores")
    return dict(score, error=0, veto=veto)


def practice(root, pins, expected, cases, trials):
    private = read(root / "private.json", pins["practice"])
    check(len(private), 52, "practice population")
    baselines = [prior.historical_reads(c) for c in private]
    exposed = [c for c in private if "public_id" not in c]
    for seed, ids in HELD.items():
        for key in ids:
            case = dict(cases[seed][key])
            case.pop("cohort")
            exposed.remove(case)
    for suite in ("stable", "changed"):
        exposed.remove(trials[(suite,) + SEEN])
    check(exposed, [], "explicit regressions")
    check(set(expected), set(AUTHORS), "author list")
    counts = Counter()

    def check_records(path, digest):
        summary = Counter()
        rows = read(path, digest)
        for i, (case, baseline, row) in enumerate(
            zip(private, baselines, rows, strict=True), 1
        ):
            check(row["id"], f"T{i:02}", "practice order")
            score = feedback(case, baseline, row)
            summary.update(score)
            counts.update(n=1, proposals=len(row["admission"]), veto=score["veto"])
        return dict(summary)

    for path, digest in pins["public"].items():
        if path.startswith("history/"):
            check_records(root / "public" / path, digest)
    for name in AUTHORS:
        rounds = pins["authors"][name]["rounds"]
        check(set(rounds), set(expected[name]), "complete practice history")
        for version, entry in rounds.items():
            summary = check_records(root / name / version / "records.json", entry["records"])
            check(summary, expected[name][version], f"{name}/{version}")
    return counts


def boundaries():
    prior.boundaries()
    place = dict(action=dict(op="place"), result=dict(status="placed"), after=dict(tick=8))
    free = dict(held=False, lifted=False)

    def sample(view, tick, value):
        return dict(
            action=dict(op="observe", view=view),
            sample_tick=tick,
            cost=1,
            result=dict(status="ok", view=view, value=value),
        )

    motion = sample("motion", 9, free)
    pose = sample("pose", 10, dict(confidence=0.8, seq=10, x=178))

    def test(steps, expected):
        check(readings(steps, 180)[-2:], expected, "exit evidence boundary")

    test([place, motion, pose], (True, True))
    test([motion, place, pose], (False, True))
    test([place, motion, pose, dict(place, after=dict(tick=11))], (False, False))
    test(
        [
            place,
            motion,
            pose,
            dict(place, action=dict(op="approach"), result=dict(status="ok")),
        ],
        (False, False),
    )
    test([dict(place, result=dict(status="misplaced")), motion, pose], (False, False))
    test([place, dict(motion, cost=0), dict(pose, sample_tick=9)], (False, False))
    test([place, dict(motion, sample_tick=8), pose], (False, True))
    for field in free:
        test([place, sample("motion", 9, dict(free, **{field: True})), pose], (False, True))
    for x, conf, valid in ((182, 0.98, True), (182.001, 0.98, False), (180, 0.799, False)):
        test(
            [place, motion, sample("pose", 10, dict(confidence=conf, seq=10, x=x))],
            (True, valid),
        )


def verify(root):
    boundaries()
    pins = read(HERE / "pins.json")
    archive = read(REV / "results.json", pins["materials"]["../recovery-revision/results.json"])
    report = read(HERE / "results.json")
    cases, baselines, trials = inputs(root, report, archive)
    records = practice(root / "exercise", pins, report["practice"], cases, trials)
    check(set(report["versions"]), set(OLD + AUTHORS), "version list")
    reference, policies, totals = {}, {}, Counter()
    for name in OLD + AUTHORS:
        counts = Counter()
        rows, groups = historical(
            root, name, cases, baselines, report, reference, archive, counts
        )
        if name in OLD and name != "c":
            reference[name] = rows
        expected = report["versions"][name]["challenges"]
        if name == "p_legacy":
            check(
                expected, report["versions"]["p"]["challenges"], "no inherited carry in pairs"
            )
        paired = challenges(root, name, trials, rows, expected, counts)
        totals.update(counts)
        metrics = (
            "n",
            "new_delivery",
            "confirmed",
            "all_five",
            "held",
            "held_refer",
            "misplaced",
            "placed_at_origin",
            "no_physical_action",
        )
        policies[name] = {
            label: {k: int(summary[k]) for k in metrics}
            for label, summary in {**groups, **paired}.items()
            if not label.endswith("_seen")
        }
    return dict(
        scope="Recorded trials only. Post-place readings do not imply acceptance or a handover. "
        "Trial totals include repeats across programs and matched conditions. "
        "Practice totals include the five public histories and are separate.",
        results_sha256=sha(HERE / "results.json"),
        admission_checker_sha256=sha(Path(prior.__file__)),
        physics_sha256=sha(Path(physics.__file__)),
        practice=records,
        trials=totals,
        policies=policies,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    result = verify(args.directory)
    if args.export:
        with args.export.open("x") as stream:
            json.dump(result, stream, indent=2, allow_nan=False)
            stream.write("\n")
    else:
        check(result, read(HERE / "admission.json"), "independent exit replay")
        print(
            "Carry evidence, physical outcomes, paid observations and grouped comparisons agree."
        )
