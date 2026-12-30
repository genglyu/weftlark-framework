"""Check whether negative information keeps a blocked request from starving a neighbor."""

from dataclasses import replace

from examples.swarm.audit import audit
from examples.swarm.ring import JOBS, ROUNDS, Setup, simulate
from weftlark.lock import canonical, require


def measure(out, save):
    states = [replace(Setup.create(4, 74100 + i, "missing"), lost=i) for i in range(4)]
    states.extend(
        Setup.create(n, seed, "missing") for n in (16, 64, 256) for seed in range(74100, 74108)
    )
    traces = out / "feedback"
    traces.mkdir()
    data = []
    for state in states:
        for delay in (None, 1, 3):
            e, c = simulate(state, 2, feedback=delay)
            require(
                (e, c) == simulate(state, 2, feedback=delay, reverse=True), "feedback_order"
            )
            stats = audit(state, 2, e, ROUNDS, JOBS)
            free = sum(x["site"] // 2 != state.lost // 2 and x["result"] == "pass" for x in e)
            healthy = (state.size - 2) * JOBS
            require(
                c["blocked_reports"] == int(delay is not None) and stats["held"] == 1,
                "wrong_veto",
            )
            data.append(
                dict(
                    cells=state.size,
                    seed=state.seed,
                    lost=state.lost,
                    delay=delay or 0,
                    reports=c["blocked_reports"],
                    demand_outside=healthy,
                    finished_outside=free,
                    missed_outside=healthy - free,
                    hops=c["hop_messages"],
                    **stats,
                )
            )
            (traces / f"{state.size}.{state.seed}.{delay or 0}.json").write_bytes(
                canonical(e) + b"\n"
            )
    save(out / "feedback.csv", data)
