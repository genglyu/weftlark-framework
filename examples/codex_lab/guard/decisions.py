"""Keep current authority and requesting a later refit as separate decisions."""

from dataclasses import dataclass

from examples.authoring import policy
from weftlark.lock import require

from .. import watch
from . import sandbox

# (which warning interrupts, which warning reopens practice)
HAND = {"original": (0, 0), "separate": (0, 3), "motion": (2, 2), "projection": (3, 3)}
RULES = (*HAND, *sandbox.CONTENDERS)


def commands(table, goal):
    policy.validate(table)
    return [
        [round(g * k / 10000) * 10 for g, k in zip(goal, row, strict=True)] for row in table
    ]


def forced(i, q, goal):
    if q is None:
        return "no_state"
    if max(map(abs, q)) > policy.TRAVEL:
        return "travel"
    if i >= 17 and max(abs(x - g) for x, g in zip(q, goal, strict=True)) > policy.TOLERANCE:
        return "unsettled"
    return None


@dataclass(frozen=True)
class Exit:
    tick: int  # 0..19 before a write, or 20 after completing the old schedule
    reason: str | None
    practice: bool

    @property
    def interrupted(self):
        return self.tick != policy.STEPS


def decide(name, goal, prefix, flags=None):
    """Only the most recent answer is actionable. Older refit flags are provisional."""
    i = len(prefix) - 1
    require(0 <= i < policy.STEPS, "invalid_tick")
    reason = forced(i, prefix[-1], goal)
    if reason in {"no_state", "travel"}:
        # With no valid motion evidence, refer to supervision, do not auto-refit.
        return Exit(i, reason, False)
    if name in HAND:
        stop, train = HAND[name]
        _, why = watch.expected(prefix, goal, stop)
        reopen = watch.expected(prefix, goal, train)[1] is not None
    else:
        require(
            name in sandbox.CONTENDERS
            and type(flags) in (tuple, list)
            and len(flags) == 2
            and all(type(x) is bool for x in flags),
            "invalid_flags",
        )
        stop, reopen = flags
        why = "monitor" if stop else None
    reason = reason or why
    return Exit(i if reason else policy.STEPS, reason, reopen)


def observe(workers, goal, plan, readings, timings=None):
    """Collect old-schedule *shadow* answers only up to its mandatory boundary.

    The driver never sends a future position or another actor's decision. Later
    responses may only enter the separate equal-prefix comparison.
    """
    answers = {name: [] for name in workers}
    for i, q in enumerate(readings):
        reason = forced(i, q, goal)
        if reason in ("no_state", "travel"):
            break
        query = sandbox.packet(goal, plan, readings[: i + 1])
        for name, proc in workers.items():
            now, after, cost = sandbox.call(proc, query)
            answers[name].append([now, after])
            if timings is not None:
                timings[name].append(cost)
        if reason:
            break
    return answers


def select(name, goal, readings, answers):
    """Exit at the first request. A separate endpoint controls for lost observations."""
    selected = None
    for i, q in enumerate(readings):
        mandatory = forced(i, q, goal)
        flags = None
        if name not in HAND and mandatory not in ("no_state", "travel"):
            flags = answers[name][i]
        current = decide(name, goal, readings[: i + 1], flags)
        if current.interrupted and selected is None:
            selected = current
        if mandatory or i + 1 == policy.STEPS:
            return selected or current, current.practice
    raise ValueError("truncated_observations")
