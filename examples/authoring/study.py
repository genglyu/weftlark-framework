"""Operate the trusted side of one offline authoring and selection experiment."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from weftlark import authoring
from weftlark.learning import History, identity
from weftlark.lock import Archive, Refusal, canonical, parse, require

from . import bench, cold, judge, plan, policy


def load(folder, name):
    return parse((folder / name).read_bytes())


def save(folder, name, value):
    with (folder / name).open("xb") as out:
        out.write(canonical(value) + b"\n")


def rows_for(h, scenes, prefix, release):
    sdk = h.scope["subject"]
    return [
        bench.run_trial(h.archive, sdk, s, f"{sdk}.{prefix}.{i}", release)
        for i, s in enumerate(scenes)
    ]


def trial(row):
    return {"run": row["run"], "evidence": row["evidence"]}


def rules(h):
    """Commit evaluation code and scenarios before exposing the practice traces."""
    return canonical(
        dict(
            holdout=plan.PAIRS,
            restart=plan.RESTART,
            practice=plan.PRACTICE,
            modules={
                mod.__name__: h.archive.put(Path(mod.__file__).read_bytes())
                for mod in (plan, policy, judge, bench)
            },
        )
    )


def prepare(h, lab, room, tool_from):
    sdk = h.scope["subject"]
    base = h.archive.publish(bench.config(), bench.behavior(canonical(policy.BASELINE)))
    parent = h.append(h.packet("seed", base, previous=None, actor="lab", reason=b"step"))
    frozen = h.archive.put(rules(h))
    scans = rows_for(h, plan.PRACTICE, "scan", base)
    public = {"robot_config/config.json": canonical(bench.config())}
    if tool_from is not None:
        receipt = load(tool_from, "practice.json")["receipt"]
        public.update(
            authoring.reference(
                Archive(tool_from / "objects"),
                receipt,
                tools=["shape.py"],
            )
        )
    for i, row in enumerate(scans):
        public[f"perception/step{i}.json"] = canonical(bench.observations(h.archive, row))
    offer = authoring.export(
        h,
        room,
        parent=parent,
        part="memory",
        format=policy.FORMAT,
        brief=Path(__file__).with_name("brief.md").read_bytes(),
        inputs=public,
    )
    save(
        lab,
        "study.json",
        dict(
            sdk=sdk,
            base=base,
            parent=parent,
            offer=offer,
            plan=frozen,
            scans=scans,
        ),
    )
    return dict(offer=offer, workspace=str(room), practice=len(scans))


def practice(h, lab, job, receiver, producer, message):
    """Only the owner can derive a local proposal from an inert submission."""
    require(producer not in ("lab.judge", "simulation.lab"), "non_independent_author")
    record = authoring.receive(
        h,
        receiver,
        active_offer=job["offer"],
        message=message,
        max_bytes=plan.MESSAGE_LIMIT,
        producer=producer,
    )
    delivery = h.get(record)
    offer = h.get(delivery["offer"])
    require(offer["part"] == "memory" and offer["format"] == policy.FORMAT, "wrong_lab")
    payload = h.get(delivery["proposal"])["payload"]
    tables = policy.candidates(h.archive.read(payload), budget=plan.BUDGET)
    frozen = h.get(job["plan"])
    attempts = lab / "declined"
    batch = identity(tables)
    require(not (lab / "practice.json").exists(), "already_submitted")
    require(not (attempts / batch).exists(), "already_evaluated")
    evidence = list(job["scans"])
    options = []
    releases = []
    for i, table in enumerate(tables):
        release = h.archive.publish(
            bench.config(), bench.behavior(canonical(table)), parent=job["base"]
        )
        rows = rows_for(h, frozen["practice"], f"practice.{batch}.{i}", release)
        evidence.extend(rows)
        releases.append(release)
        if all(map(plan.acceptable, rows)):
            # Minimize worst normalized terminal deviation, then command variation.
            worst = max(
                max(
                    r["grade"]["error_um"] / policy.TOLERANCE,
                    r["grade"]["speed_um_s"] / judge.SPEED,
                )
                for r in rows
            )
            motion = sum(
                abs(a - b)
                for u, v in zip([[0, 0]] + table[:-1], table, strict=True)
                for a, b in zip(u, v, strict=True)
            )
            options.append((worst, motion, i))
    result = dict(receipt=record, rows=evidence, choices=options, releases=releases)
    if options:
        chosen = min(options)[-1]
        release = releases[chosen]
    if not options or h.get(release)["artifacts"] == h.get(job["base"])["artifacts"]:
        attempts.mkdir(exist_ok=True)
        save(attempts, batch, h.store(result))
        raise Refusal("unchanged" if options else "no_eligible_table")
    # Only practice can be retried. Keep unsuccessful rows in the learning
    # history without treating their copies of the initial scans as new data.
    previous = [parse(path.read_bytes()) for path in sorted(attempts.glob("*"))]
    for ref in previous:
        old = h.get(ref)["rows"]
        require(old[: len(job["scans"])] == job["scans"], "wrong_practice")
        evidence.extend(old[len(job["scans"]) :])
    save(lab, "practice.json", result)
    method = canonical(
        dict(
            receipt=record,
            selected=chosen,
            eligible=options,
            declined=previous,
            owner=h.archive.put(Path(__file__).read_bytes()),
        )
    )
    change = h.propose(
        offer["parent"],
        release,
        part=offer["part"],
        author="local.slides",
        method=method,
        practice=[dict(group=plan.group(job["sdk"], r["scene"]), **trial(r)) for r in evidence],
        plan=h.archive.read(job["plan"]),
        holdout=[plan.group(job["sdk"], s) for s in frozen["holdout"]],
    )
    save(lab, "change.json", change)
    return dict(eligible=len(options), submitted=len(tables), selected=chosen, change=change)


def counts(rows):
    return dict(
        episodes=len(rows),
        outcomes=dict(Counter(r["result"] for r in rows)),
        asks=dict(Counter(q for r in rows for q in r["asks"])),
        commands=sum(r["commands"] for r in rows),
        receipts=sum(r["receipts"] for r in rows),
    )


def review(h, lab, job):
    """Evaluate once in a new process, referencing only the trusted archive."""
    change = load(lab, "change.json")
    c = h.get(change)
    require(c["parent"] == identity(h.history()[-1]) == job["parent"], "stale_selection")
    require(c["plan"] == job["plan"], "wrong_plan")
    chosen = c["candidate"]
    conditions = h.get(c["plan"])["holdout"]
    before = rows_for(h, conditions, "before", job["base"])
    after = rows_for(h, conditions, "after", chosen)
    trials = [
        dict(
            group=plan.group(job["sdk"], a["scene"]),
            before=trial(a),
            after=trial(b),
            finding=plan.compare(a, b),
        )
        for a, b in zip(before, after, strict=True)
    ]
    report = dict(before=before, after=after, findings=[r["finding"] for r in trials])
    review_id = h.review(change, reviewer="lab.judge", report=canonical(report), trials=trials)
    save(lab, "review.json", report | {"id": review_id})
    selection = h.append(
        h.packet(
            "promote",
            chosen,
            previous=job["parent"],
            review=review_id,
            actor="simulation.lab",
            reason=b"fixed settling and fault checks on all pairs",
        )
    )
    save(lab, "selection.json", selection)
    return dict(
        before=counts(before),
        after=counts(after),
        selection=selection,
        findings=dict(Counter(report["findings"])),
    )


def restore(h, lab, job, source):
    """Exercise independent reinstallation and a rollback in this lab only."""
    picked = load(lab, "selection.json")

    def stage(key, s):
        return h.resolve(
            key,
            evidence=canonical(
                {
                    "sdk": job["sdk"],
                    "fixture": "two.slides.1",
                    "masses_g": bench.MASSES_G[job["sdk"]],
                    "load": s["load"],
                    "max_goal_um": policy.TARGET_LIMIT,
                    "axes": tuple(ch["name"] for ch in bench.config()["inputs"]),
                    "period_ns": int(bench.config()["tick_ns"]),
                }
            ),
            assess=plan.assess,
        )

    def verify_refusal(key, scene, code):
        try:
            stage(key, scene)
        except Refusal as exc:
            require(str(exc) == code, "unexpected_refusal")
        else:
            raise AssertionError(code)

    verify_refusal(picked, plan.scene(1100, 5000, 5000), "outside_domain")
    verify_refusal(picked, plan.scene(None, 5000, 5000), "domain_unknown")
    releases = {stage(picked, s) for s in plan.RESTART}
    require(len(releases) == 1, "inconsistent_release")
    rows = cold.restart(source, h, lab / "runtime", releases.pop(), plan.RESTART)
    require(all(map(plan.acceptable, rows)), "restart_failed")
    rollback = h.append(
        h.packet(
            "rollback",
            job["base"],
            previous=picked,
            actor="simulation.lab",
            reason=b"exercise recovery of old version in disposable lab",
        )
    )
    verify_refusal(picked, plan.RESTART[0], "stale_selection")
    old = stage(rollback, plan.RESTART[0])
    require(old == job["base"], "wrong_recovery")
    control = rows_for(h, plan.RESTART, "rollback", old)
    save(lab, "restore.json", dict(restart=rows, rollback=control, selection=rollback))
    return dict(restart=counts(rows), rollback=counts(control), selection=rollback)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="trusted RoboHarness checkout")
    parser.add_argument("lab", type=Path, help="private receiver directory")
    parser.add_argument("--bin", type=Path, default=Path("target/release"))
    commands = parser.add_subparsers(dest="op", required=True)
    start = commands.add_parser("prepare")
    start.add_argument("sdk", choices=bench.MASSES_G)
    start.add_argument("workspace", type=Path, help="new empty author directory")
    start.add_argument("--tool-from", type=Path, help="share only shape.py from this prior lab")
    learn = commands.add_parser("practice")
    learn.add_argument("--producer", required=True, help="host-observed author, input on stdin")
    commands.add_parser("review")
    commands.add_parser("restore")
    args = parser.parse_args()
    lab = args.lab.resolve()
    if args.op == "prepare":
        sdk = args.sdk
        room = args.workspace.resolve()
        require(not room.is_relative_to(lab) and not lab.is_relative_to(room), "separate_roots")
        lab.mkdir(parents=True, exist_ok=False)
    else:
        job = load(lab, "study.json")
        sdk = job["sdk"]
    bench.setup(args.source, sdk)
    h = History(
        Archive(lab / "objects"),
        args.bin / "weftlark-learn",
        subject=sdk,
        world="simulation",
        domain=plan.domain(sdk),
    )
    if args.op == "prepare":
        result = prepare(h, lab, room, args.tool_from)
    else:
        require(h.archive.read(job["plan"]) == rules(h), "plan_changed")
        if args.op == "practice":
            message = sys.stdin.buffer.read(plan.MESSAGE_LIMIT + 1)
            result = practice(h, lab, job, args.bin / "weftlark-author", args.producer, message)
        elif args.op == "review":
            result = review(h, lab, job)
        else:
            result = restore(h, lab, job, args.source)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
