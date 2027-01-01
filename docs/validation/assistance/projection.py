"""Project time-bounded observations. Never synthesize motion or exit records."""

from __future__ import annotations

import json
from copy import deepcopy

from archive import BASE, MS, digest

EXAMPLE = json.loads((BASE / "protocol/examples/cooperation/assistance-example.json").read_bytes())


def acquisition(run, role, row, captures, config):
    # Original scans are reused with new simulated headers, as in timing.py.
    # One failed pose stops after a single scan pair. Only include actual jobs.
    schedule = config["schedules"][row["mode"]]
    timeline = row[role]
    pairs = sum(job["label"] == "laser" for job in timeline)
    assert pairs in (1, 2) and (role == "D" or pairs == 2)
    releases, raw, times = [], [], []
    for tick, payload in zip(schedule[role][:pairs], captures[role][:pairs], strict=True):
        times.extend([tick, tick + 17])
        releases.append(((tick + config["pair_arrival"]) * MS, "laser"))
        raw.append(["pair", tick, tick + 17, payload])
    if role == "D":
        shutter = schedule["camera"]
        end = shutter + config["panorama_duration"]
        times.extend([shutter, end])
        releases.append((end * MS, "decode"))
        raw.append(["panorama", shutter, end, captures["panorama"]])
    assert sorted(releases) == [(job["release"], job["label"]) for job in timeline]
    previous = 0
    for job in timeline:
        assert max(previous, job["release"]) <= job["start"] <= job["finish"]
        previous = job["finish"]
    done = previous if role == "D" else row["c_ready"]
    margin = config["clock_error"]
    lower, upper = (min(times) - margin) * MS, (max(times) + margin) * MS
    assert MS <= lower <= upper <= previous <= done
    return dict(
        raw=digest([run, role, "simulated.ms", raw]),
        lower_ns=str(lower),
        upper_ns=str(upper),
        processed_ns=str(done),
    )


def question(index, case):
    # Assigned independently of timing, eligibility, downstream job and gap.
    run = f"session.{index}"
    unit = case.split("-")[1]
    q = deepcopy(EXAMPLE["request"])
    q.update(
        run=run,
        order=unit + ".1",
        tray="tray." + unit,
        route=digest(["synthetic.route", run, unit, "car.D"]),
        read_pin=digest(["synthetic.read", run, unit, "car.C", "car.D"]),
        mapping=digest(["synthetic.mapping", run, q["clock"], q["clock_epoch"]]),
    )
    return q


def observation(q, row, captures, config):
    # Reconstruct readiness and the prospective time budget independently
    # of the archive's result, late_reason and metered outcome.
    remote, local = (acquisition(q["run"], k, row, captures, config) for k in "DC")
    sent, arrival = row["d_ready"], row["arrival"]
    assert int(remote["processed_ns"]) <= sent <= arrival - config["one_way_injected"] * MS
    assert int(local["processed_ns"]) <= arrival <= row["registered"]
    ready = max(row["registered"], config["availability_gate"] * MS)
    assert row["ready"] == ready
    ready_by, decision = int(q["ready_by_ns"]), int(q["decision_ns"])
    start, end = row["check_start"], row["check_end"]
    assert max(ready, ready_by) <= start <= end
    first = min(int(s["lower_ns"]) for s in (remote, local))
    expiry = min(int(q["until_ns"]), first + int(q["ttl_ns"]))
    assert row["expiry"] == expiry
    if end > decision:
        # Do not backfill a future failure or even an eventual pose label.
        return None
    bound = config["check_budget"] * MS
    sight = row["geometry"] == "seen"
    timely = ready <= ready_by and end <= start + bound < expiry
    read = dict(
        request=digest(q),
        pin=q["read_pin"],
        mapping=q["mapping"],
        remote=remote,
        local=local,
        sent_ns=str(sent),
        arrived_ns=str(arrival),
        registered_ns=str(row["registered"]),
        ready_ns=str(ready),
        check_ns=str(start),
        bound_ns=str(bound),
        checked_ns=str(end),
        seen="pass" if sight else "unknown",
        live="pass" if row["checked"] else "unknown",
    )
    # A hypothetical read-end consumer. The archive has no such receipt.
    if timely and sight and row["checked"]:
        read.update(used_ns=str(end), proof=digest(["synthetic.read.consumed", read, end]))
    else:
        read.update(used_ns=None, proof=None)
    return read


def custody(q, read, gap):
    seal = digest(read)

    def coverage(a, b):
        return dict(
            from_ns=str(a),
            through_ns=str(b),
            state="pass",
            proof=digest(["synthetic.interval", seal, a, b]),
        )

    # The gap marker has no measured duration. Leave its immediate
    # neighborhood uncovered instead of minting a continuous proof.
    marker = 280 * MS
    step = 1 if gap else 0
    return dict(
        conclusion=seal,
        keeper=q["keeper"],
        through_ns=q["decision_ns"],
        segments=[
            coverage(int(read["used_ns"]), marker - step),
            coverage(marker + step, int(q["decision_ns"])),
        ],
    )


def project(root, timing, captures):
    config = json.loads((root / "inputs/timing.json").read_bytes())
    base, changed = {}, {}
    for index, ((arm, case), row) in enumerate(timing.items()):
        q = question(index, case)
        read = observation(q, row, captures[case], config)
        packet = dict(
            request=q, read=read, custody=None, action=None, channel=None, outcome=None
        )
        if read is not None and read["used_ns"] is not None:
            packet["custody"] = custody(q, read, False)
            changed[arm, case, True] = dict(packet, custody=custody(q, read, True))
        base[arm, case, False] = packet
    assert len(base) == 512 and len(changed) == 343
    return base | changed
