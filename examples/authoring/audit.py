"""Recheck recorded deliveries, learning decisions, commands and physical scores offline."""

import argparse
import json
from pathlib import Path

from weftlark.authoring import check
from weftlark.learning import History, decide, identity
from weftlark.lock import Archive, canonical, digest, parse, require

from . import bench, calibration, judge, plan, policy, reopen
from .study import counts, load, trial


def evidence(store, row, seen):
    raw = parse(store.read(row["evidence"]))
    require(row == raw["row"] | {"evidence": row["evidence"]}, "changed_row")
    require(row["run"] not in seen, "reused_run")
    seen.add(row["run"])
    binding = parse(store.read(row["pin"]))
    require(
        binding["world"] == "simulation"
        and binding["run"] == row["run"]
        and binding["release_id"] == row["release"]
        and binding["configure"] == bench.config()
        and store.read(binding["artifacts"]["scenario"]) == canonical(row["scene"]),
        "wrong_binding",
    )
    release = parse(store.read(row["release"]))
    memory = store.read(release["artifacts"]["memory"])
    for key, data in bench.behavior(memory).items():
        expected = release["artifacts"][key]
        require(expected == (None if data is None else digest(data)), "wrong_release")
    samples, events = raw["truth"], raw["log"]
    steps = len(samples)
    require(steps == row["commands"] == row["receipts"], "wrong_count")
    require(all(e["pin"] == row["pin"] for e in events), "wrong_trace")
    goal = row["scene"]["goal"]
    grade = judge.grade(samples, goal)
    require(grade == row["grade"], "wrong_score")
    grades = [grade[k] for k in ("target", "constraints", "history")]
    outcome = "failure" if "fail" in grades else "unknown" if "unknown" in grades else "success"
    require(row["result"] == outcome == events[-1]["outcome"], "wrong_outcome")
    require(
        [e["op"] for e in events[-4:]] == ["finish", "effect", "verify", "exit"]
        and events[-3]["sampled_ns"] == events[-1]["now"] == steps * policy.TICK
        and events[-3]["exited"] is True,
        "wrong_exit",
    )
    decide_at = policy.player(memory, goal)
    cursor = 1
    for i in range(steps + int(bool(row["asks"]))):
        t = i * policy.TICK
        reading = None
        if events[cursor]["op"] == "observe":
            obs = events[cursor]
            require(
                obs["now"] == obs["sampled_ns"] == t and obs["sample"] == i + 1, "bad_sample"
            )
            previous = samples[i - 1][0] if i else (0, 0)
            require(
                len(obs["values"]) == 2
                and all(
                    abs(a - b) <= 5.000001 for a, b in zip(previous, obs["values"], strict=True)
                ),
                "unexpected_reading",
            )
            reading = bench.native.Reading(tuple(obs["values"]), t)
            cursor += 1
        action = decide_at(t, reading)
        if i == steps:
            require(
                isinstance(action, bench.native.Attention)
                and events[cursor]["op"] == "ask"
                and [action.reason] == row["asks"] == [events[cursor]["reason"]],
                "wrong_help",
            )
            cursor += 1
        else:
            batch = events[cursor : cursor + 3]
            require(
                isinstance(action, bench.native.Action)
                and [e["op"] for e in batch] == ["propose", "commit", "ack"]
                and all(e["now"] == t and e["seq"] == i + 1 for e in batch)
                and batch[0]["values"] == batch[1]["values"] == list(action.values)
                and batch[1]["ends_ns"] == t + policy.TICK,
                "wrong_motion",
            )
            cursor += 3
    require(cursor == len(events) - 4, "unexpected_event")


def describe(rows):
    silent = [r["grade"] for r in rows if r["result"] == "failure" and not r["asks"]]
    return counts(rows) | dict(
        failure_without_request=len(silent),
        speed_only_without_request=sum(
            s["error_um"] <= policy.TOLERANCE and s["speed_um_s"] > judge.SPEED for s in silent
        ),
    )


def audit(root, sdk, binaries, *, redesign=False):
    lab = root / ("redesign" if redesign else f"{sdk}-lab")
    domain = plan.domain(sdk)
    if redesign:
        domain = canonical(parse(domain) | {"load": [2160, 2240]})
    store = Archive(lab / "objects")
    h = History(
        store,
        binaries / "weftlark-learn",
        subject=sdk,
        world="simulation",
        domain=domain,
    )
    choices = h.history()
    require(len(choices) == (2 if redesign else 3), "wrong_history")
    seed, selected = choices[:2]
    job, practice = load(lab, "study.json"), load(lab, "practice.json")
    review = load(lab, "review.json")
    frozen = h.get(job["plan"])
    require(
        frozen["practice"] == (reopen.PROBES if redesign else plan.PRACTICE)
        and frozen["holdout"] == (reopen.TESTS if redesign else plan.PAIRS),
        "wrong_plan",
    )
    require(
        job["parent"] == identity(seed)
        and job["base"] == seed["release_id"]
        and load(lab, "selection.json") == identity(selected),
        "wrong_history",
    )
    record = h.get(practice["receipt"])
    offer, p = h.get(job["offer"]), h.get(record["proposal"])
    refs = {p["payload"], *p["tools"].values(), *p["knowledge"].values()}
    packet = dict(
        offer=offer,
        proposal=p,
        current=identity(seed),
        inventory=[digest(store.read(k)) for k in refs],
    )
    require(check(packet) == record["proposal"] and record["offer"] == job["offer"], "handoff")
    inputs = h.get(offer["inputs"])
    for i, row in enumerate(job["scans"]):
        public = parse(store.read(inputs[f"perception/step{i}.json"]))
        require(public == bench.observations(store, row), "unapproved_inputs")
    tool = p["tools"]["shape.py"]
    if "library/index.json" in inputs:
        index = parse(store.read(inputs["library/index.json"]))
        require(
            index["tools"] == {"shape.py": tool}
            and index["knowledge"] == {}
            and inputs[f"library/{tool}"] == tool,
            "wrong_reference",
        )
    change = h.get(load(lab, "change.json"))
    method = h.get(change["method"])
    report = h.get(selected["review"])
    require(
        report["change"] == identity(change)
        and change["plan"] == job["plan"]
        and change["author"] == "local.slides"
        and method["receipt"] == practice["receipt"]
        and record["producer"] not in (report["reviewer"], selected["actor"])
        and method["selected"] == min(practice["choices"])[-1]
        and change["candidate"]
        == selected["release_id"]
        == practice["releases"][method["selected"]]
        and h.get(report["report"]) | {"id": identity(report)} == review,
        "wrong_review",
    )
    for i, choice in enumerate(choices):
        packet = dict(
            history=h.history()[:i],
            selection=choice,
            base=None,
            candidate=None,
            change=None,
            review=None,
        )
        if i == 1:
            packet.update(
                base=h.get(seed["release_id"]),
                candidate=h.get(change["candidate"]),
                change=change,
                review=report,
            )
        decide(binaries / "weftlark-learn", packet)
    programs = policy.candidates(store.read(p["payload"]), budget=plan.BUDGET)
    memory = h.get(selected["release_id"])["artifacts"]["memory"]
    require(store.read(memory) == canonical(programs[method["selected"]]), "wrong_memory")
    declined = [h.get(k) for k in method.get("declined", [])]
    attempts = len(programs) + sum(len(previous["releases"]) for previous in declined)
    require(
        [r["scene"] for r in practice["rows"]] == frozen["practice"] * (1 + attempts)
        and change["practice"]
        == [dict(group=plan.group(sdk, r["scene"]), **trial(r)) for r in practice["rows"]],
        "practice_history",
    )
    seen = set()
    for row in practice["rows"]:
        evidence(store, row, seen)
    for s, before, after, test in zip(
        frozen["holdout"], review["before"], review["after"], report["trials"], strict=True
    ):
        require(
            s == before["scene"] == after["scene"]
            and before["release"] == seed["release_id"]
            and after["release"] == selected["release_id"]
            and test
            == dict(
                group=plan.group(sdk, s),
                before=trial(before),
                after=trial(after),
                finding=plan.compare(before, after),
            ),
            "wrong_pair",
        )
        evidence(store, before, seen)
        evidence(store, after, seen)
    nominal = [r for r in review["after"] if r["scene"]["fault"] == "none"]
    summary = dict(
        sdk=sdk,
        producer=record["producer"],
        tool=tool,
        references="library/index.json" in inputs,
        candidate_count=len(programs),
        eligible=len(practice["choices"]),
        chosen=method["selected"],
        memory=memory,
        bytes=len(store.read(memory)),
        practice=counts(practice["rows"]),
        episodes=len(seen),
        baseline=describe([r for r in review["before"] if r["scene"]["fault"] == "none"]),
        local=describe(nominal),
        worst_error_um=max(r["grade"]["error_um"] for r in nominal),
        worst_speed_um_s=max(r["grade"]["speed_um_s"] for r in nominal),
        faults=describe([r for r in review["after"] if r["scene"]["fault"] != "none"]),
    )
    if redesign:
        old, gaps = reopen.gaps(root)
        require(
            store.read(h.get(job["base"])["artifacts"]["memory"]) == old
            and frozen["diagnostic_sources"] == [r["evidence"] for r in gaps],
            "wrong_gap",
        )
        return summary | {
            "gaps": len(gaps),
            "without_request": sum(not r["asks"] for r in gaps),
        }
    restore = load(lab, "restore.json")
    rollback = choices[-1]
    require(
        restore["selection"] == identity(rollback) and rollback["release_id"] == job["base"],
        "wrong_rollback",
    )
    cold = Archive(lab / "runtime/objects")
    require(all(not (cold.root / key).exists() for key in refs), "unexpected_author_artifact")
    for s, new, old in zip(plan.RESTART, restore["restart"], restore["rollback"], strict=True):
        require(
            new["scene"] == old["scene"] == s
            and plan.acceptable(new)
            and new["release"] == selected["release_id"]
            and old["release"] == job["base"],
            "wrong_restart",
        )
        evidence(cold, new, seen)
        evidence(store, old, seen)
    control = root / f"{sdk}-controls"
    lab_rows = load(control, "controls.json")
    require(lab_rows["refusal"] == "wrong_offer", "wrong_recipient")
    other = Archive(control / "objects")
    require(
        [r["grade"] for r in nominal] == [r["grade"] for r in lab_rows["rows"]["local"]],
        "replay_mismatch",
    )
    for rows in lab_rows["rows"].values():
        require([r["scene"] for r in rows] == [r["scene"] for r in nominal], "wrong_controls")
        for row in rows:
            evidence(other, row, seen)
    return summary | dict(
        episodes=len(seen),
        controls={k: describe(rows) for k, rows in lab_rows["rows"].items()},
        restart=counts(restore["restart"]),
        rollback=counts(restore["rollback"]),
    )


def audit_calibration(root, binaries, studies):
    lab = root / "calibration"
    history = calibration.history(lab, binaries)
    store = history.archive
    experiment = load(lab, "experiment.json")
    frozen = load(lab, "frozen.json")
    pairs = load(lab, "test.json")
    require(len(history.history()) == 1, "exploration_promoted")
    receipt = history.get(frozen["receipt"])
    p = history.get(receipt["proposal"])
    refs = {p["payload"], *p["tools"].values(), *p["knowledge"].values()}
    offer = history.get(experiment["offer"])
    require(
        check(
            dict(
                offer=offer,
                proposal=p,
                current=identity(history.history()[0]),
                inventory=[digest(store.read(k)) for k in refs],
            )
        )
        == receipt["proposal"],
        "wrong_assembly",
    )
    memories = [history.get(r)["artifacts"]["memory"] for r in frozen["releases"]]
    tables = policy.candidates(store.read(p["payload"]), budget=3)
    require(
        memories == [identity(t) for t in tables]
        and memories[:2] == [s["memory"] for s in studies],
        "wrong_transfer",
    )
    seen = set()

    def verify_rows(rows, scene):
        for row, release in zip(rows, frozen["releases"], strict=True):
            require(row["release"] == release and row["scene"] == scene, "wrong_pair")
            evidence(store, row, seen)

    oracle = 0
    for mass, probes, choice, group in zip(
        calibration.LOADS, frozen["probes"], frozen["choices"], pairs, strict=True
    ):
        verify_rows(probes, plan.scene(mass, 9500, -11200))
        require(calibration.choose([r["grade"] for r in probes]) == choice, "wrong_choice")
        scenes = [
            plan.scene(mass + offset, *goal)
            for goal in calibration.GOALS
            for offset in (-20, 20)
        ]
        for rows, scene in zip(group, scenes, strict=True):
            verify_rows(rows, scene)
            oracle += any(plan.acceptable(r) for r in rows)
    return calibration.summarize(frozen["choices"], pairs) | dict(
        episodes=len(seen),
        oracle=oracle,
        tool=p["tools"]["combine.py"],
        calibration=sum(map(len, frozen["probes"])),
    )


def verify(root, binaries):
    results = [audit(root, sdk, binaries) for sdk in bench.MASSES_G]
    shift = audit_calibration(root, binaries, results)
    revised = audit(root, calibration.SDK, binaries, redesign=True)
    require(len({r["tool"] for r in [*results, revised]}) == 1, "different_tools")
    require(
        len({r["memory"] for r in [*results, revised]}) == len(results) + 1, "unchanged_table"
    )
    return dict(
        episodes=sum(r["episodes"] for r in [*results, shift, revised]),
        fixtures=results,
        calibration=shift,
        redesign=revised,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--bin", type=Path, default=Path("target/release"))
    args = parser.parse_args()
    print(json.dumps(verify(args.root, args.bin), indent=2))
