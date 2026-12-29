"""Local wall time for each warm prefix, including checked transport for Codex code."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from time import perf_counter_ns

from weftlark.lock import require

from . import decisions, design, first, sandbox


def distribution(elapsed):
    times = sorted(elapsed)
    n = len(times)
    require(n > 0 and times[0] >= 0, "invalid_profile")
    return dict(
        calls=n,
        p50_ns=times[(n - 1) // 2],
        p99_ns=times[(99 * n - 1) // 100],
        max_ns=times[-1],
        over_5ms=sum(v > 5000000 for v in times),
        over_50ms=sum(v > 50000000 for v in times),
    )


def measure(root):
    # Measure on all the same reference prefixes, including the shadow prefixes
    # after a discretionary alarm. No simulation step, I/O to an SDK or scoring.
    slots = ("separate", *sandbox.CONTENDERS)
    wall = defaultdict(list)
    engaged = defaultdict(list)
    rows = [pair for sdk in design.SDKS for pair in first.read(root, sdk)]
    with sandbox.group() as workers:
        for proc in workers.values():
            sandbox.call(proc, sandbox.packet([0, 0], [[0, 0]] * 20, [[0, 0]]))
        for case, row in rows:
            ref = row["reference"]
            for i in range(len(row["answers"]["a1"])):
                for slot in slots:
                    start = perf_counter_ns()
                    prefix = ref["q"][: i + 1]
                    flags = None
                    if slot != "separate":
                        query = sandbox.packet(case.goal, ref["writes"], prefix)
                        flags = sandbox.call(workers[slot], query)[:2]
                    end = decisions.decide(slot, case.goal, prefix, flags)
                    elapsed = perf_counter_ns() - start
                    wall[slot].append(elapsed)
                    if flags is not None:
                        require(flags == row["answers"][slot][i], "changed_reply")
                    exit_info = row["exits"][slot]
                    if i <= exit_info["tick"]:
                        engaged[slot].append(elapsed)
                        require(
                            end.interrupted == (i == exit_info["tick"]),
                            "wrong_alarm",
                        )
                    if i == min(19, exit_info["tick"]):
                        require(end.practice == exit_info["practice"], "wrong_refit")
    return {k: dict(all=distribution(wall[k]), active=distribution(engaged[k])) for k in slots}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    args = cli.parse_args()
    print(json.dumps(measure(args.root), indent=2, sort_keys=True))
