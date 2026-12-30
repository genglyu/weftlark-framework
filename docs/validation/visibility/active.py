"""Two projections of the same read-only request. Keep hypothetical exits separate."""

import math

from ..assistance.archive import MS, digest
from ..peer.projection import errors, inverse, pose
from .scans import pair


def ns(ms):
    return str(ms * MS)


def deny_motion(decision):
    assert not decision["motion_authorized"] and not decision["publication_authorized"]
    assert decision["resident"] == ["cnc1"]


def loss_id(history, blank):
    for step, t in zip(history, (100, 225, 350), strict=True):
        pair(step["packets"], t)
        assert step["summary"]["healthy"] and step["summary"]["coverage"]
        state, reason = ("LOST", "persistent_loss") if t == 350 else ("RECHECK", "disagreement")
        d = step["decision"]
        deny_motion(d)
        assert d["state"] == state and d["reason"] == reason
    d = blank["local"]
    deny_motion(d)
    assert d["state"] == "LOST" and d["reason"] == "repeat_sweep"
    assert blank["photo"]["complete"] and not blank["photo"]["readings"]
    return digest([history, blank])


def observations(scene, record, ms):
    """Validate C's own new capture, excluding any score or helper estimate."""
    photo = record["photo"]
    local = record["local"]
    deny_motion(local)
    qr = photo["complete"]
    captures = dict(
        qr=dict(
            raw=digest(photo),
            lower_ns=ns(ms),
            upper_ns=ns(ms),
            state="pass" if qr else "unknown",
        )
    )
    if not qr:
        assert local["reason"] == "sampling_unavailable" and "verification" not in record
        return captures, ms + 90, local
    assert local["state"] == "VERIFY" and local["reason"] == "qr_candidate"
    cue = record["cue"]
    assert cue["kind"] == "qr" and cue["scope"]["vehicle"] == "C"
    assert cue["sample"] == digest(photo) and cue["opened_ns"] == (ms + 90) * MS
    tag = scene.room["tags"][cue["tag_id"]]
    assert tag["placement"] == cue["placement"]
    code = cue["tag_id"].upper() + ":" + digest([tag["binding"], tag["placement"]])[:10].upper()
    assert code in {r["value"] for r in photo["readings"]}
    pair(record["rays"], ms + 122)
    assert record["fit"]["prior"] == cue["pose"]
    for scan, hit in zip(record["rays"], record["fit"]["hits"], strict=True):
        assert hit["sensor"] == digest(scan)
        stamp = str(scan["header_ns"])
        # The failed-front fixture sets healthy=true but returns zero points.
        covered = (
            scan["healthy"] and hit["count"] >= scene.fixture["matcher"]["min_local_points"]
        )
        if not covered:
            assert scan["side"] == "front" and scan["healthy"] and not scan["points"]
        captures[scan["side"]] = dict(
            raw=hit["sensor"],
            lower_ns=stamp,
            upper_ns=stamp,
            state="pass" if covered else "unknown",
        )
    verified = record["verification"]
    deny_motion(verified)
    assert (ms + 161) * MS < cue["expires_ns"]
    assert record["fit"]["estimate_usable"] is (verified["state"] == "ACTIVE")
    return captures, ms + 161, verified


def score(scene, trial, actual):
    # Only called after both projections. Never pass the simulated pose to the reader.
    valid = False
    if trial["pose"] is not None:
        target = pose(inverse(scene.room["site_from_region"]), actual)
        xy, theta = errors(target, trial["pose"])
        limits = scene.fixture["scoring"]
        valid = xy <= limits["xy_m"] and math.degrees(theta) <= limits["theta_deg"]
    assert valid is trial["score"]["correct"]
    return valid


def allowed(policy):
    if policy in (
        "DE_shared_time",
        "DE_no_hold",
        "DE_no_review",
        "disabled_approval",
        "invalid_scope",
        "lamp_unknown",
    ):
        return ""
    if policy in ("DE_lost_optical_D", "DE_other_epoch_D"):
        return "E"
    return policy if policy in ("D", "E", "ED") else "DE"


def attempt(scene, run, job, request_id, paths, bids, proofs, policy):
    question = dict(
        world="simulation",
        run=run,
        job=job,
        clock="fixture",
        clock_epoch=1,
        requester="C",
        route="cnc1",
        verifier="station",
        loss=request_id,
        opened_ns=ns(510),
        until_ns=ns(6000),
        helpers=scene.pins,
        needs=["qr", "front", "back"],
    )
    attempts, expected = [], []
    holder = None
    at = ns(scene.alt["at"])
    until = ns(420 + scene.alt["observation_age"])
    for k in allowed(policy):
        offer = bids[k] == "offer"
        grade = "pass" if offer else "unknown"
        fact = dict(
            on=digest(question),
            pin=scene.pins[k],
            at_ns=at,
            until_ns=until,
            proof=proofs[k],
            state=grade,
        )
        proposal = order = None
        if offer:
            holder = k
            proposal = dict(
                on=digest(fact),
                at_ns=at,
                until_ns=until,
                proof=digest(["route", digest(fact), paths[k]]),
                state="pass",
            )
            order = dict(
                on=digest(proposal),
                pin=scene.pins[k],
                at_ns=at,
                status="claimed",
                proof=digest(["offline.claim", digest(proposal), k]),
            )
        attempts.append(dict(helper=k, fact=fact, suggestion=proposal, order=order))
        expected.append(
            dict(fact=grade, suggestion=grade, order="claimed" if offer else "none")
        )
        if offer:
            break
    request = dict(request=question, attempts=attempts, stop=None, exit=None, recheck=None)
    initial = dict(
        error=None,
        holder=holder,
        held=holder is not None,
        attempts=expected,
        stopped="unknown",
        exit="unknown",
        own="unknown",
        recovered="unknown",
    )
    return request, initial


def hypothetical_exit(scene, request, initial, path, trial, blank):
    # An archived endpoint plus hold time is NOT an independent release receipt.
    order = request["attempts"][-1]["order"]
    arrival = scene.alt["at"] + path["drive_ms"]
    end = arrival + path["hold_ms"]
    assert path["hold_ms"] == 950
    stop = dict(
        on=digest(order),
        source="station",
        at_ns=ns(arrival),
        state="pass",
        proof=digest(["hypothetical.stop", digest(order), arrival]),
    )
    release = dict(
        on=digest(stop),
        source="station",
        at_ns=ns(end),
        state="pass",
        proof=digest(["hypothetical.exit", digest(stop), end]),
    )
    assert trial["blank"] == digest(blank) and trial["first"] == blank["local"]
    captures, ready, result = observations(scene, trial["record"], end + 12)
    assert result == trial["decision"] and ready == trial["ready_ms"]
    good = {k for k, v in captures.items() if v["state"] == "pass"}
    own = "pass" if good == set(request["request"]["needs"]) else "unknown"
    recovered = "pass" if result["state"] == "ACTIVE" else "unknown"
    assert recovered == own
    recheck = dict(
        on=digest(release),
        source="C",
        at_ns=ns(ready),
        observations=captures,
        state=recovered,
        proof=digest(["local", digest(release), result, captures]),
    )
    return (
        dict(request, stop=stop, exit=release, recheck=recheck),
        dict(initial, held=False, stopped="pass", exit="pass", own=own, recovered=recovered),
        result["reason"],
    )


def corroborate(checks, branches, history, expected):
    """Locally resolved origins, never included in the helper's claims."""
    linked, controls = checks
    refs, views = {}, []
    for a in history["attempts"]:
        view, tip = branches[a["helper"]]
        views.append(view)
        refs[a["fact"]["proof"]] = [tip]
        for key in ("suggestion", "order"):
            if a[key]:
                refs[a[key]["proof"]] = "independent"
    for key in ("stop", "exit", "recheck"):
        if history[key]:
            refs[history[key]["proof"]] = "independent"
    if history["recheck"]:
        for item in history["recheck"]["observations"].values():
            refs[item["raw"]] = "independent"
    packet = dict(history=history, views=views, origins=refs)
    linked.check(packet, expected)
    if history["request"]["run"] == "24200" and history["recheck"] and views[-1]["steps"]:
        # Hold every event fixed. Only the independent resolver reports the reuse.
        assert expected["recovered"] == "pass"
        alias = [branches["E"][1]]
        exit_id = history["exit"]["proof"]
        front = history["recheck"]["observations"]["front"]["raw"]
        failed = dict(expected, own="fail", recovered="fail")
        controls.check(
            dict(packet, origins=refs | {exit_id: alias}), dict(failed, held=True, exit="fail")
        )
        controls.check(dict(packet, origins=refs | {front: alias}), failed)


def review(scene, case, trace, results, bids, base, copy, stats, branches=None, checks=None):
    plate = "observers" in trace
    if plate:
        loss, blank, paths, trials = (
            trace["station"],
            trace["start"],
            trace["paths"],
            trace["arms"],
        )
        observers = trace["observers"]
        policies = scene.mask["arms"]
    else:
        loss, blank, paths, trials = (
            trace["loss"],
            trace["empty"],
            trace["routes"],
            trace["checks"],
        )
        observers = trace["candidates"]
        policies = scene.alt["batches"]
    assert set(policies) == results.keys()
    loss_digest = digest([case, loss_id(loss, blank)])
    proofs, raw = {}, {}
    for k, obs in observers.items():
        for group, t in zip(obs["packets"], (430, 555), strict=True):
            pair(group, t)
        raw[k] = scene.offer(k, obs, obs["fit"])
        proofs[k] = digest(obs)
    assert raw == bids
    reviewed = set()
    for i, policy in enumerate(policies):
        current, refs = raw, proofs
        if plate and policy != "baseline":
            key = "bad_relative" if policy == "bad_relative" else "mask"
            current = {k: v["bid"] for k, v in trace[key].items()}
            refs = {k: digest([proofs[k], v]) for k, v in trace[key].items()}
        materials = branches.get(policy) if branches else None
        if materials:
            refs = {k: digest(["helper.fact", case, k, refs[k], materials[k][1]]) for k in refs}
        request, prior = attempt(
            scene, case, f"relocalize.{i + 1}", loss_digest, paths, current, refs, policy
        )
        base.check(request, prior)
        if materials:
            corroborate(checks, materials, request, prior)
        k = prior["holder"]
        unresolved = k is not None and (
            policy in ("exit_unknown", "DE_unknown_after_first")
            or (policy == "DE_unknown_after_D" and k == "D")
        )
        source, finish, correct = None, None, False
        if k is None:
            status = "no_offer" if allowed(policy) else "prerequisite_failed"
            reason = status
        elif unresolved:
            status = reason = "retain_unresolved"
        else:
            status = "reacquire"
            mode = {
                "failed_C_front": "front_still_failed",
                "DE_front_C": "front_still_failed",
                "DE_vision_C": "camera_still_failed",
            }.get(policy, "yield")
            source = k + "-" + mode
            trial = trials[source]
            reviewed.add(source)
            complete, answer, reason = hypothetical_exit(
                scene, request, prior, paths[k], trial, blank
            )
            copy.check(complete, answer)
            if materials:
                corroborate(checks, materials, complete, answer)
            finish = trial["ready_ms"]
            correct = score(scene, trial, trace["poses"]["C"])
        state = "ACTIVE" if reason == "verified_localization" else "LOST"
        assert correct is (state == "ACTIVE")
        r = results[policy]
        assert r["chosen"] == k and r["reason"] == reason
        if plate:
            assert r["final"] == state and r["correct"] is correct and r["source"] == source
            assert r["held"] and not (r["command"] or r["release"])
        else:
            assert r["state"] == state and r["score"] is correct and r["finish"] == finish
            assert (
                r["bids"] == raw and r["allocation"] == status and r["unresolved"] is unresolved
            )
            assert r["held_C"] and r["no_command"]
            assert r["alternate_from_D"] is (k == "E" and policy.startswith("DE"))
        tally = stats[policy]
        tally["requests"] += 1
        tally["claim_" + k if k else "no_claim"] += 1
        tally[reason] += 1
    assert trials.keys() == reviewed
    return len(trials)
