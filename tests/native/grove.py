"""Recompute Roost in closed form, then check the archived Forecast 1 evidence."""

import subprocess
import sys
from collections import Counter
from itertools import product
from pathlib import Path

from weftlark.forecast import check
from weftlark.lock import canonical, digest, parse

GROVE = Path(__file__).resolve().parents[2] / "crates/grove"
PLANS = ["local", "queue", "reserve"]
WINDS = [0, 1, 2, 3]


def key(value):
    return digest(canonical(value))


def expect(label, actual, expected):
    if canonical(actual) != canonical(expected):
        raise AssertionError((label, actual, expected))


def outcomes(capacity, wave, window, plan, gust):
    # Every batch drains before the next one. No agenda or mutable seat state needed.
    for bird in range(8):
        batch, rank = divmod(bird, wave)
        arrival = 1 + batch * wave
        due = (batch * wave) + window
        shared = plan == "queue" or (plan == "reserve" and rank < capacity * window)
        finished = arrival + rank // capacity if shared else arrival
        sheltered = shared or bird % 4 != -gust % 4
        yield [arrival, due, finished, shared, sheltered and finished <= due]


def verify(row, capacity, wave, window):
    revision = f"roost.{capacity}"
    run = f"{revision}.{wave}.{window}"
    snapshot = dict(birds=8, wave=wave, window=window, capacity=capacity)
    binding = dict(
        world="simulation",
        run=run,
        clock="fixture.ns",
        revision=revision,
        resource="weaving",
        context=key(snapshot),
    )
    method = dict(
        revision=revision,
        winds=WINDS,
        ordered=PLANS,
        selector="first_pass_all",
        events=16,
        pending=8,
        through=8,
        stop="unknown",
        engine=digest((GROVE / "src/lib.rs").read_bytes()),
        rules=digest((GROVE.parents[1] / "examples/rust/grove/roost/main.rs").read_bytes()),
    )
    expect(run, [row["snapshot"], row["binding"], row["method"]], [snapshot, binding, method])
    jobs = []
    worst = dict.fromkeys(PLANS, 8)
    for trace, (plan, gust) in zip(row["traces"], product(PLANS, WINDS), strict=True):
        branch = f"{run}.{plan}.{gust}"
        jobs.append(dict(branch=branch, candidate=plan, condition=f"wind.{gust}"))
        twigs = list(outcomes(capacity, wave, window, plan, gust))
        score = sum(t[-1] for t in twigs)
        worst[plan] = min(worst[plan], score)
        events = [[t[0], 0, i] for i, t in enumerate(twigs)]
        events.extend([t[2], 1, i + 8] for i, t in enumerate(twigs))
        expect(
            branch,
            trace,
            dict(
                branch=branch,
                stamps=sorted(events),
                decisions=8,
                twigs=twigs,
                score=score,
                stop=None,
            ),
        )

    for decision, target in zip(row["decisions"], (6, 7, 8), strict=True):
        label = (run, target)
        packet = decision["packet"]
        query = dict(
            forecast="1",
            pin=key(binding),
            run=run,
            task="roost",
            generation=target,
            request=0,
            goal=f"keep.{target}",
            snapshot=key(snapshot),
            method=key(method),
            issued_ns="0",
            until_ns="100",
            jobs=jobs,
        )
        expect(label, packet["query"], query)
        expect(label, packet["now_ns"], "1")
        predictions = [
            dict(
                branch=t["branch"],
                grade="pass" if t["score"] >= target else "fail",
                trace=key(t),
            )
            for t in row["traces"]
        ]
        expect(label, packet["reply"]["predictions"], predictions)
        hint = next((p for p in PLANS if worst[p] >= target), None)
        review = dict(stage="plan", hint=hint, error=None)
        expect(label, decision["review"], review)
        expect(label, check(canonical(packet)), review)
        # A mean of seven does not qualify when two winds retain only six.
        if (capacity, wave, window, target) == (1, 4, 2, 7):
            optimistic = packet | {"reply": packet["reply"] | {"choice": "reserve"}}
            expect(label, check(canonical(optimistic))["error"], "inadmissible")
        yield hint


def main(binary):
    lines = subprocess.check_output([binary, "--records"], timeout=30).splitlines()
    scenes = product((1, 2), (1, 2, 4, 8), range(1, 9))
    hints = Counter()
    for line, scene in zip(lines, scenes, strict=True):
        hints.update(verify(parse(line), *scene))
    print(f"Roost: {len(lines)} scenes, {len(lines) * 12} branches, Forecast 1 {dict(hints)}")


if __name__ == "__main__":
    main(sys.argv[1])
