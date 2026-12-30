"""Project only the archived synthetic raw bundles and extant static matching copies."""

from ..assistance.archive import MS, digest
from ..peer.projection import near, pose
from .scans import pair


def inspect(scene, k, obs, raw, attempt, wrong=False):
    m = attempt["mask"]
    assert m["source"] == digest(raw) and m["panel"] == digest(obs["cue"])
    assert m["sensor"] == scene.ext[k]
    body = pose(m["sensor"], obs["cue"]["relative"][0])
    if wrong:
        body = pose(body, [0, 0.24, 0])
    assert near(body, m["pose"], 1e-10, 1e-10)
    for j, arm in enumerate(m["arms"]):
        head = raw[j // 2][j % 2]
        assert scene.removals(body, head) == arm
        if not arm["ok"]:
            assert j == len(m["arms"]) - 1 and m["reason"] == attempt["bid"] == "inconsistent"
            assert "result" not in m and "fit" not in attempt and attempt["pose"] is None
            return "inconsistent"
    assert m["reason"] == "versioned_copy" and len(m["arms"]) == 4 and not wrong
    filtered = []
    for i, both in enumerate(raw):
        copy = []
        for j, head in enumerate(both):
            remove = set(m["arms"][2 * i + j]["omit"])
            copy.append(
                dict(head, points=[p for n, p in enumerate(head["points"]) if n not in remove])
            )
        filtered.append(copy)
    assert digest(filtered) == m["result"]
    scene.fit(filtered, attempt["fit"])
    assert attempt["fit"]["fits"][0]["prior"] == obs["fit"]["fits"][0]["prior"]
    result = scene.offer(k, obs, attempt["fit"])
    assert result == attempt["bid"]
    return result


def view(scene, review, run, k, raw, m):
    """Original stream first. A rejected copy leaves no derived event."""
    tags = {}
    for i, group in enumerate(raw):
        pair(group, (430, 555)[i])
        for scan in group:
            tag = f"{scan['side']}.{i + 1}"
            tags[tag] = dict(capture=digest(scan), count=len(scan["points"]))
    source = dict(
        world="simulation",
        run=run,
        clock="fixture",
        clock_epoch=1,
        observer=k,
        subject="C",
        pin=scene.pins[k],
        frame="base." + k,
        calibration=scene.mount[k],
        raw=digest(raw),
        lower_ns=str(420 * MS),
        upper_ns=str(572 * MS),
        until_ns=str(670 * MS),
        streams=tags,
    )
    root = digest(source)
    total = sum(t["count"] for t in tags.values())
    remaining = {t: dict(original=x["count"], remaining=x["count"]) for t, x in tags.items()}
    packet = dict(source=source, steps=[], now_ns=str(620 * MS))
    expected = dict(
        error=None,
        root=root,
        tip=root,
        original=total,
        remaining=total,
        streams=remaining,
        history=[],
        match="pass",
        allowed=["hazard_input", "static_match"],
        forbidden=["clearance", "receiver_pose"],
    )
    review.check(packet, expected)
    if "result" not in m:
        return total, None, {}
    removed = {t: arm["omit"] for t, arm in zip(tags, m["arms"], strict=True)}
    proof = digest(["simulation.relative", root, m["panel"], m["sensor"], m["pose"]])
    step = dict(
        parent=root,
        output=digest(["static_match", root, scene.method, m["result"]]),
        method=scene.method,
        relative=dict(on=root, state="pass", proof=proof),
        until_ns=source["until_ns"],
        removed=removed,
    )
    count = sum(map(len, removed.values()))
    for tag in remaining:
        remaining[tag]["remaining"] -= len(removed[tag])
    tip = digest(step)
    copy_packet = dict(packet, steps=[step])
    review.check(
        copy_packet,
        dict(
            expected,
            tip=tip,
            remaining=total - count,
            history=[dict(tip=tip, before=total, removed=count, after=total - count)],
            allowed=["static_match"],
            forbidden=["clearance", "hazard_input", "receiver_pose"],
        ),
    )
    return total, count, {"baseline": (packet, root), "static_copy": (copy_packet, tip)}


def plate_score(sample, score, summary):
    """Join the held-out labels only after the reader has answered."""
    raw = sample["input"]
    m = sample["mask"]["mask"]
    assert score == sample["score"]
    assert digest(raw) == sample["source"] == score["warning_digest"] == m["source"]
    assert score["reason"] == m["reason"] and score["bid"] == sample["mask"]["bid"]
    labels = sample["labels"]
    for hits, head in zip(labels, raw[0] + raw[1], strict=True):
        assert hits == sorted(set(hits)) and all(0 <= j < len(head["points"]) for j in hits)
    original = sum(map(len, labels))
    assert 0 < original == score["raw"] == score["warning_stream"]
    summary["plate"] += original
    if "result" not in m:
        assert score["copy_omitted"] is None
        return
    dropped = sum(
        len(set(hits).intersection(arm["omit"]))
        for hits, arm in zip(labels, m["arms"], strict=True)
    )
    assert dropped == score["copy_omitted"]
    summary["plate_removed"] += dropped
    summary["plate_fully_removed"] += int(original == dropped)


def audit(scene, case, trace, row, review, totals):
    branches = {"baseline": {}, "static_copy": {}}
    for i, k in enumerate("DE"):
        obs = trace["observers"][k]
        scene.fit(obs["packets"], obs["fit"])
        for j, item in enumerate([None, *trace["strip"][2 * i : 2 * i + 2]]):
            raw, attempt = (
                (obs["packets"], trace["mask"][k])
                if item is None
                else (item["input"], item["mask"])
            )
            result = inspect(scene, k, obs, raw, attempt)
            run = case if item is None else f"{case}.{k}.{j}"
            original, removed, pair_of_views = view(scene, review, run, k, raw, attempt["mask"])
            name = ("baseline", "20mm", "100mm")[j]
            counter = totals[k + "." + name]
            counter["traces"] += 1
            counter["original"] += original
            if removed is not None:
                counter["copies"] += 1
                counter["removed"] += removed
                counter["offers"] += int(result == "offer")
            else:
                counter["no_copy"] += 1
            if item is None:
                for policy in branches:
                    branches[policy][k] = pair_of_views[policy]
                assert (
                    inspect(scene, k, obs, raw, trace["bad_relative"][k], True)
                    == row["bad"][k]
                    == "inconsistent"
                )
                assert result == row["static"][k]
                counter["copy_" + attempt["fit"]["reason"]] += 1
                counter["raw_" + obs["fit"]["reason"]] += 1
                base, copy = [f["fits"][0]["hits"][1] for f in (obs["fit"], attempt["fit"])]
                assert base["inliers"] == copy["inliers"]
                for label, hit in [("raw", base), ("copy", copy)]:
                    for key in ("original", "count", "inliers"):
                        counter["first_back_" + label + "_" + key] += hit[key]
                ratio = scene.fixture["matcher"]["min_fixed_ratio"]
                counter["first_back_ratio_crossed"] += int(
                    base["inliers"] < ratio * base["count"]
                    and copy["inliers"] >= ratio * copy["count"]
                )
            else:
                score = row["strip"][2 * i + j - 1]
                assert score["agent"] == k and score["gap"] == scene.mask["offsets"][j - 1]
                plate_score(item, score, counter)
    return branches
