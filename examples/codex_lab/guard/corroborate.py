"""Separate raising attention from requesting a takeover in the slide study.

The caller streams only the primary readings and decisions already available.
A contemporaneous second channel can cover part of the history. It never
replaces a primary measurement or cancels a mandatory stop.
"""

from dataclasses import dataclass

from examples.authoring.policy import STEPS
from weftlark.lock import require

from .decisions import forced

WIDTHS = (1, 2, 3, 6, STEPS)
MODES = {
    "immediate": (0, 0),
    "repeat": (0, 1),
    **{f"last{w}_{50 * d}": (w, d) for w in WIDTHS for d in (0, 1)},
}


@dataclass(frozen=True)
class Decision:
    tick: int
    practice: bool
    cause: str
    opened: int | None
    queries: int
    read: int
    acquired: int
    disputed: bool


def arbitrate(goal, frames, review, *, width, delay):
    """Open once, pass the same observation window to the reviewer until exit.

    With a one-tick turnaround, only the previous vote can authorize the
    current switch, and the primary must still be asking. Missing reviews
    never supply a positive vote. There is no retrospective authorization.
    """
    require((width, delay) in MODES.values(), "other_review_mode")
    pending = disputed = False
    opened = None
    queries = read = 0

    def finish(tick, reason, train):
        seen = min(STEPS, tick + 1)
        acquired = 0
        if width > 1:
            acquired = seen
        elif width == 1 and opened is not None:
            acquired = seen - opened
        return Decision(tick, train, reason, opened, queries, read, acquired, disputed)

    for i, (q, alarm, train) in enumerate(frames):
        reason = forced(i, q, goal)
        if reason in ("no_state", "travel"):
            return finish(i, reason, False)
        require(type(alarm) is type(train) is bool, "invalid_monitor_output")
        if reason:
            return finish(i, reason, train)
        if alarm:
            if opened is None:
                opened = i
            if delay and pending:
                return finish(i, "forecast", train)
            if i + delay < STEPS:
                accepted = True
                if width:
                    start = max(0, opened + 1 - width)
                    queries += 1
                    check = review(start, i)
                    require(check is None or type(check) is bool, "bad_review")
                    if check is not None:
                        read = i - start + 1
                    accepted = check is True
                    disputed |= not accepted
                if not delay and accepted:
                    return finish(i, "forecast", train)
                pending = accepted
        else:
            pending = False
        if i + 1 == STEPS:
            return finish(STEPS, "completed", train)
    raise ValueError("truncated_primary_frames")


def assess(goal, points, answers, review):
    def frames():
        replies = iter(answers)
        for q in points:
            # No monitor is invoked on missing or out-of-range observations.
            yield q, *next(replies, (None, None))

    return {
        name: arbitrate(goal, frames(), review, width=w, delay=d)
        for name, (w, d) in MODES.items()
    }
