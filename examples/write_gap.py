"""Synthetic final-veto observations. No device or write, including on a pass."""

import argparse
import json
from pathlib import Path

from examples.lifecycle_peer import identity
from examples.shared_dependencies import FAULT, MS, bindings, fixture, run, sample, withdraw


def replay(binary, site, chosen, source, loss, lag, gap, feed="live", mid=None):
    """Try distinct veto positions on the same read-only timeline.

    Only the simulated monitor and event scheduler use the fault schedule.
    Host sees reports through the current instant and the proposed use time.
    """
    assert feed in ("live", "missing", "old")
    assert gap >= 0 and (lag is None or lag >= 0)
    assert mid is None or 0 <= mid <= gap
    registered = None if lag is None else loss + lag
    start = int(site["start"])
    channel = "interlock" if feed == "live" else "interval"
    units = {}
    events = []
    for u, binding in zip(site["units"], chosen, strict=True):
        c = int(u["point"])
        w = c + gap
        assert start <= c <= w < int(site["until"])
        units[u["job"]] = (c, source in binding["selection"]["members"])
        for b in sorted({c, w, c if mid is None else c + mid}):
            failed = [source] if b >= loss else []
            event = sample(binding, channel, start, b, failed)
            event["hypothetical_write_ns"] = str(w)
            for port in binding["route"]:
                if port["member"] != source:
                    continue
                if feed == "missing":
                    del event["reports"][port["provider"]]
                elif feed == "old" and b > c:
                    # Replay only what the initial observer knew at c, not the later truth.
                    old = sample(binding, channel, start, c, [source] if c >= loss else [])
                    event["reports"][port["provider"]] = old["reports"][port["provider"]]
            events.append(event)
    if registered is not None and registered < int(site["until"]):
        events.append(withdraw(source, registered))
    events.sort(key=lambda e: (int(e["at_ns"]), e["op"] == "check"))
    outcome = run(binary, site, 5, chosen, events, channel)

    for check in outcome["checks"]:
        c, selected = units[check["job"]]
        b, w = int(check["last_block_ns"]), int(check["hypothetical_write_ns"])
        assert c <= b <= w == c + gap
        accessible = not (selected and registered is not None and registered <= b)
        assert (check["access"] == "ok") == accessible
        # Scoring only. The open left endpoint gives a simultaneous notice priority.
        missed = selected and accessible and loss <= w
        assert missed == (selected and (lag is None or b - lag < loss) and loss <= w)
        if not accessible:
            health = None
        elif selected and feed == "missing":
            health = "unknown"
        elif selected and feed == "old" and c < b:
            health = "fail" if loss <= c else "unknown"
        else:
            health = "fail" if selected and loss <= b else "pass"
        assert check["health"] == health
        expected = (
            "fail"
            if health in (None, "fail")
            else ("unknown" if health == "unknown" or b < w else "pass")
        )
        assert check["decision"] == expected
        assert not (missed and check["decision"] == "pass")
        check.update(first_check_ns=str(c), directory_only_miss=missed)
    return dict(
        occurred_ns=str(loss),
        detected_ns=None,
        registered_ns=None if registered is None else str(registered),
        monitor=feed,
        input_digest=identity(events),
        checks=outcome["checks"],
    )


def exercise(binary):
    site = fixture()
    chosen = bindings(site, 5)
    c = FAULT
    assert int(site["units"][1]["point"]) == c
    cases = []
    for gap in (0, 1, MS):
        w = c + gap
        for lag in (0, 1, 1_500_000, None):
            critical = {c, w}
            if lag is not None:
                critical.update((c - lag, w - lag))
            for loss in sorted({edge + d for edge in critical for d in (-1, 0, 1)}):
                trial = replay(binary, site, chosen, "common", loss, lag, gap, mid=gap // 2)
                cases.append(trial)
                unit = [x for x in trial["checks"] if x["job"] == "test.1"]
                assert [int(x["last_block_ns"]) for x in unit] == sorted({c, c + gap // 2, w})
                assert [x["directory_only_miss"] for x in unit] == sorted(
                    (x["directory_only_miss"] for x in unit), reverse=True
                )
                if gap == MS and lag == 1 and loss in (w - 1, w, w + 1):
                    assert unit[-1]["directory_only_miss"] == (loss == w)
                    assert unit[-1]["decision"] == ("pass" if loss > w else "fail")
                    assert unit[0]["health"] == "pass" and unit[0]["decision"] == "unknown"

    # With no notice, a loss just before or just after use gives identical
    # observable replies when fresh evidence stops at the initial read.
    # Put w between consecutive initial samples so no other station gets
    # information that distinguishes the two histories either.
    w = c + MS // 2
    for feed in ("missing", "old"):
        visible = []
        for loss in (w - 1, w + 1):
            trial = replay(binary, site, chosen, "common", loss, None, w - c, feed)
            cases.append(trial)
            point = next(
                x
                for x in trial["checks"]
                if x["job"] == "test.1" and int(x["last_block_ns"]) == w
            )
            assert point["decision"] == "unknown" and point["directory_only_miss"] == (loss < w)
            visible.append(
                [
                    {k: v for k, v in x.items() if k != "directory_only_miss"}
                    for x in trial["checks"]
                ]
            )
        assert cases[-2]["input_digest"] == cases[-1]["input_digest"]
        assert visible[0] == visible[1]
    return cases


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    result = exercise(args.binary)
    if args.save:
        with args.save.open("x", encoding="utf-8") as f:
            for row in result:
                print(json.dumps(row, sort_keys=True), file=f)
    print(
        "write gap |",
        len(result),
        "scenarios |",
        sum(len(t["checks"]) for t in result),
        "checks | actual=null",
    )
