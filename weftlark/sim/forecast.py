"""A separate MuJoCo world for bounded identification and action rehearsal."""

from dataclasses import asdict, dataclass

from .evidence import (
    ENCODER_ERROR,
    LAG_LIMIT,
    PEAK_LIMIT,
    POSITION_LIMIT,
    SPEED_LIMIT,
    STATION_UM,
)
from .mechanics import Fixture, MuJoCo
from .skill import TARGET_UM, WARNING_UM, Feedback, Program, RecoveryProgram

# Only the advisor sees this bank. It receives no parameters from the execution plant.
HYPOTHESES = (8, 28, 44, 56)
EXTRA_DRAG = (68, 80, 92, 96, 100)
# Bench heuristic chosen from pilot traces. This is not a protocol threshold.
FIT_LIMIT_UM = 1_000


@dataclass(frozen=True)
class Prediction:
    program: str
    steps: int
    peak_lag_um: int
    peak_speed_um_s: int
    terminal_error_um: int
    terminal_speed_um_s: int

    def admissible(self, respect_warning):
        # A continuation can meet the job tolerance yet immediately request attention again.
        limit = min(LAG_LIMIT, WARNING_UM - ENCODER_ERROR) if respect_warning else LAG_LIMIT
        return (
            self.peak_lag_um <= limit
            and self.peak_speed_um_s <= PEAK_LIMIT
            and self.terminal_error_um <= POSITION_LIMIT
            and self.terminal_speed_um_s <= SPEED_LIMIT
        )


def replay(drag, past):
    plant = MuJoCo()
    plant.reset(Fixture(drag=drag))
    squared = 0
    for frame in past:
        predicted = plant.advance(frame.setpoint)
        squared += (predicted.tool * 1e6 - frame.encoder) ** 2
    return plant, squared


def simulate(drag, past, program):
    plant, _ = replay(drag, past)
    last = past[-1].setpoint if past else 0
    peak_lag = peak_speed = count = 0
    # Evaluate the remaining stroke and a fixed settling allowance in a separate world.
    while last < TARGET_UM:
        last = program.next_target(last)
        state = plant.advance(last)
        count += 1
        peak_lag = max(peak_lag, abs(last - state.tool * 1e6))
        peak_speed = max(peak_speed, abs(state.load_speed) * 1e6)
    for _ in range(40):
        state = plant.advance(last)
        peak_lag = max(peak_lag, abs(last - state.tool * 1e6))
        peak_speed = max(peak_speed, abs(state.load_speed) * 1e6)
    return Prediction(
        program.name,
        count,
        round(peak_lag),
        round(peak_speed),
        round(abs(state.load * 1e6 - STATION_UM)),
        round(max(abs(state.tool_speed), abs(state.load_speed)) * 1e6),
    )


def plan(
    history: tuple[Feedback, ...] = (),
    *,
    respect_warning=True,
    check_fit=True,
    expand=False,
    allow_fine=False,
):
    """Propose a named program. The gate still requires a new observation and explicit resume."""
    if any(type(frame) is not Feedback for frame in history):
        raise TypeError("the advisor accepts only prior setpoints and measured encoders")
    costs = {drag: replay(drag, history)[1] for drag in HYPOTHESES} if history else {}
    drag = min(costs, key=costs.get) if costs else HYPOTHESES[0]
    rmse = (costs[drag] / len(history)) ** 0.5 if history else None
    initial_rmse = rmse
    expanded = expand and rmse is not None and rmse > FIT_LIMIT_UM
    if expanded:
        costs.update({d: replay(d, history)[1] for d in EXTRA_DRAG})
        drag = min(costs, key=costs.get)
        rmse = (costs[drag] / len(history)) ** 0.5
    rejected = check_fit and rmse is not None and rmse > FIT_LIMIT_UM
    catalog = RecoveryProgram if allow_fine else Program
    choices = (
        [] if rejected else [simulate(drag, history, catalog(name)) for name in catalog.steps]
    )
    allowed = [p for p in choices if p.admissible(respect_warning)]
    selected = min(allowed, key=lambda p: p.steps).program if allowed else None
    return dict(
        prefix_steps=len(history),
        respect_warning=respect_warning,
        check_fit=check_fit,
        expanded=expanded,
        initial_rmse_um=round(initial_rmse) if initial_rmse is not None else None,
        fit_rmse_um=round(rmse) if rmse is not None else None,
        reason="poor_fit" if rejected else "selected" if selected else "no_program",
        estimated_drag=drag,
        fit_squared_um={str(d): round(v) for d, v in costs.items()},
        predictions=[
            asdict(p) | {"admissible": p.admissible(respect_warning)} for p in choices
        ],
        selected=selected,
    )
