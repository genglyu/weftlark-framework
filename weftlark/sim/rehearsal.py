"""Rail application of Forecast 1. Uses unmodified simulation engines via reset/advance."""

from dataclasses import asdict
from time import perf_counter_ns

from ..forecast import Rehearsal, check, predict
from ..lock import canonical, parse, require
from .evidence import ENCODER_ERROR
from .forecast import EXTRA_DRAG, FIT_LIMIT_UM, HYPOTHESES, estimate, simulate
from .gate import CLOCK, DEADLINE_NS, GOAL
from .mechanics import TICK_NS, Fixture
from .skill import Feedback, RecoveryProgram


def describe(engine):
    return dict(
        engine=type(engine).__name__,
        version=engine.version,
        image=getattr(engine, "image_id", None),
    )


def method(engine, catalog, source):
    return dict(
        backend=describe(engine),
        source=source,
        scope="simulation.rail.1",
        initial=asdict(Fixture()),
        tick_ns=TICK_NS,
        randomness="fixed_inputs_no_sampling",
        hypotheses=HYPOTHESES,
        expanded=EXTRA_DRAG if catalog is RecoveryProgram else (),
        estimate="minimum_encoder_rmse",
        fit_limit_um=FIT_LIMIT_UM,
        programs=catalog.steps,
        revision=catalog.revision,
        budget=len(catalog.steps),
        cutoff="abstain",
        rank="least_steps_then_name",
        settle_ticks=40,
        constraints="station.160.v1.with_local_warning",
        review_hold_ticks=1,
    )


def snapshot(history, fit, *, now_ns, reviewing, poor_fit):
    require(len(history) * TICK_NS == now_ns, "missing_observation")
    return canonical(
        dict(
            clock=CLOCK,
            as_of_ns=now_ns,
            period_ns=TICK_NS,
            time_error_ns=0,
            encoder_error_um=ENCODER_ERROR,
            calibration="gauge.1",
            applied_target_and_encoder_um=history,
            estimate=fit,
            poor_fit=poor_fit,
            reviewing=reviewing,
        )
    )


class RailModel:
    """An internal engine instance, with no reference to the task environment."""

    def __init__(self, engine, catalog):
        self.engine = engine
        self.catalog = catalog

    def __call__(self, data, spec, name, condition):
        belief, config = parse(data), parse(spec)
        require(
            config["backend"] == describe(self.engine)
            and config["programs"] == self.catalog.steps,
            "wrong_model",
        )
        drag = belief["estimate"]["estimated_drag"]
        require(condition == "drag." + str(drag), "wrong_assumption")
        if belief["poor_fit"]:
            return "unknown", canonical(dict(reason="poor_fit"))
        frames = tuple(Feedback(*f) for f in belief["applied_target_and_encoder_um"])
        trajectory = []
        hold = config["review_hold_ticks"] if belief["reviewing"] else 0
        projection = simulate(
            drag,
            frames,
            self.catalog(name),
            backend=self.engine,
            trajectory=trajectory,
            hold_steps=hold,
        )
        grade = "pass" if projection.admissible(True) else "fail"
        return grade, canonical(
            dict(
                projection=asdict(projection),
                target_and_predicted_encoder_um=trajectory,
                internal_ticks=len(frames) + len(trajectory) + config["settle_ticks"],
            )
        )


def fastest(rows):
    return min((parse(r.data)["projection"]["steps"], r.candidate) for r in rows)[1]


class Advisor:
    """Synchronous offline planning. The host clock and the simulated clock are distinct."""

    def __init__(self, archive, inspection, model, spec, checker):
        self.archive = archive
        self.model = model
        self.spec = spec
        self.checker = checker
        self.now = 0
        self.receiver = Rehearsal(
            archive,
            inspection,
            task="transfer",
            generation=1,
            goal=GOAL,
            clock=lambda: self.now,
        )
        self.queries = []

    def plan(self):
        return self.respond((), request=0, now_ns=0, until_ns=DEADLINE_NS)

    def respond(self, history, *, request, now_ns, until_ns):
        self.now = now_ns
        start = perf_counter_ns()
        fit, error = estimate(
            history, expand=bool(self.spec["expanded"]), backend=self.model.engine
        )
        poor = error is not None and error > self.spec["fit_limit_um"]
        data = snapshot(history, fit, now_ns=now_ns, reviewing=bool(request), poor_fit=poor)
        condition = "drag." + str(fit["estimated_drag"])
        question = self.receiver.ask(
            snapshot=data,
            method=canonical(self.spec),
            jobs=[(name, condition) for name in self.spec["programs"]],
            request=request,
            until_ns=until_ns,
        )
        answer = predict(
            self.archive, question, self.model, fastest, budget=self.spec["budget"]
        )
        result, packet = self.receiver.accept(question, answer)
        require(self.checker.request(packet) == result, "forecast_disagreement")
        elapsed = perf_counter_ns() - start
        batch = self.archive.put(canonical(packet))
        # A separate sensitivity test. The host latency is not the task clock.
        delayed = packet | {"now_ns": str(now_ns + elapsed)}
        timed = check(canonical(delayed))
        require(self.checker.request(delayed) == timed, "latency_disagreement")
        self.queries.append(dict(batch=batch, elapsed_ns=elapsed, charged_error=timed["error"]))
        name = result["hint"]
        return fit | dict(
            selected=name,
            batch=batch,
            reason="poor_fit" if poor else "selected" if name else "no_program",
        )


def measurement_error(trajectory, path):
    """Stop at the first changed command. Never score a counterfactual as an observation."""
    squared = n = 0
    for (target, predicted), actual in zip(trajectory, path, strict=False):
        if target != actual["command"]:
            break
        squared += (predicted - actual["readings"]["encoder"]) ** 2
        n += 1
    return n, round((squared / n) ** 0.5) if n else None
