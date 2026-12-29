"""Use existing engines as interchangeable private predictors for a simulated rail."""

import argparse
import csv
import gzip
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path

from weftlark.forecast import check
from weftlark.lock import Archive, canonical, parse, require
from weftlark.sim import forecast, gate, mechanics, rehearsal, skill
from weftlark.sim.audit import audit
from weftlark.sim.episode import Experiment, run
from weftlark.sim.evidence import Sensors
from weftlark.sim.gate import configuration
from weftlark.sim.mechanics import TICK_NS, Fixture, MuJoCo
from weftlark.sim.rehearsal import Advisor, RailModel, describe, measurement_error, method
from weftlark.sim.skill import Program, RecoveryProgram
from weftlark.sim.transport import Lines, PhysX

from . import default_adapter
from .python_peer import ScopedPeer

SOURCE = Path(mechanics.__file__).parent


def inspect_forecasts(archive, pin, record):
    """Recheck each query against the execution prefix, including intervening holds."""
    decisions = [record["planning"]] if record["planning"] else []
    decisions.extend(record["decisions"])
    asks = {e["request"]: e for p, _ in record["events"] if (e := p["event"])["op"] == "ask"}
    rows = []
    for index, (decision, entry) in enumerate(zip(decisions, record["batches"], strict=True)):
        packet = parse(archive.read(entry["batch"]))
        q, r = packet["query"], packet["reply"]
        require(
            decision["batch"] == entry["batch"]
            and check(canonical(packet))
            == dict(
                stage="review" if q["request"] else "plan",
                hint=decision["selected"],
                error=None,
            ),
            "wrong_prediction",
        )
        require(
            q["pin"] == pin
            and q["run"] == record["setup"]["run"]
            and q["goal"] == gate.GOAL
            and q["task"] == "transfer"
            and q["generation"] == 1,
            "wrong_query",
        )
        require(parse(archive.read(r["query"])) == q, "wrong_question")
        require(
            q["method"] == parse(archive.read(record["release"]))["artifacts"]["model"],
            "wrong_model",
        )
        belief = parse(archive.read(q["snapshot"]))
        issued = int(q["issued_ns"])
        n = decision["prefix_steps"]
        require(n * TICK_NS == issued == belief["as_of_ns"], "wrong_time")
        if q["request"]:
            ask = asks[q["request"]]
            require(
                int(ask["at_ns"]) + 3 * TICK_NS == issued and ask["until_ns"] == q["until_ns"],
                "wrong_request",
            )
        else:
            require(
                index == 0
                and issued == 0
                and r["choice"] == record["setup"]["initial"]["name"],
                "wrong_plan",
            )
        actual = [[p["command"], p["readings"]["encoder"]] for p in record["path"][:n]]
        require(actual == belief["applied_target_and_encoder_um"], "unobserved_input")
        fit = belief["estimate"]
        require(all(decision[k] == v for k, v in fit.items()), "wrong_estimate")
        spec = parse(archive.read(q["method"]))
        require(
            {j["candidate"] for j in q["jobs"]} == spec["programs"].keys(), "wrong_candidates"
        )
        require(n == 0 or fit["fit_squared_um"], "missing_fit")
        require(
            not fit["fit_squared_um"]
            or fit["fit_squared_um"][str(fit["estimated_drag"])]
            == min(fit["fit_squared_um"].values()),
            "wrong_fit",
        )
        expected_input = rehearsal.snapshot(
            actual,
            fit,
            now_ns=issued,
            reviewing=bool(q["request"]),
            poor_fit=decision["reason"] == "poor_fit",
        )
        require(expected_input == archive.read(q["snapshot"]), "wrong_snapshot")
        selected = []
        eligible = []
        grades = {}
        for j, p in zip(q["jobs"], r["predictions"], strict=True):
            t = parse(archive.read(p["trace"]))
            require(
                t == j | dict(grade=p["grade"], query=r["query"], data=t["data"])
                and p["branch"] == j["branch"],
                "wrong_trace",
            )
            data = parse(archive.read(t["data"]))
            require(j["condition"] == f"drag.{fit['estimated_drag']}", "wrong_assumption")
            if belief["poor_fit"]:
                require(data == {"reason": "poor_fit"} and p["grade"] == "unknown", "poor_fit")
            else:
                projected = forecast.Prediction(**data["projection"])
                require(
                    projected.program == j["candidate"]
                    and p["grade"] == ("pass" if projected.admissible(True) else "fail"),
                    "misgraded",
                )
                if projected.admissible(True):
                    eligible.append((projected.steps, j["candidate"]))
            grades[j["candidate"]] = p["grade"]
            if j["candidate"] == r["choice"]:
                selected = data["target_and_predicted_encoder_um"]
        require(r["choice"] == (min(eligible)[1] if eligible else None), "wrong_choice")
        length, rmse = measurement_error(selected, record["path"][n:])
        require(not selected or length, "unused_hint")
        delayed = packet | {"now_ns": str(issued + entry["elapsed_ns"])}
        require(
            check(canonical(delayed))["error"] == entry["charged_error"], "wrong_time_replay"
        )
        initial = fit["fit_squared_um"].get(str(forecast.HYPOTHESES[0]))
        rows.append(
            dict(
                run=q["run"],
                request=q["request"],
                issued_ns=issued,
                budget_ns=int(q["until_ns"]) - issued,
                wall_us=entry["elapsed_ns"] // 1000,
                charged_error=entry["charged_error"],
                prior_rmse_um=round((initial / n) ** 0.5) if n else None,
                fit_rmse_um=fit["fit_rmse_um"],
                estimated_drag=fit["estimated_drag"],
                program=r["choice"],
                grades=" ".join(f"{k}={v}" for k, v in grades.items()),
                expected_steps=len(selected),
                compared_steps=length,
                encoder_rmse_um=rmse,
                batch=entry["batch"],
            )
        )
    return rows


def save_table(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


class Bench:
    def __init__(self, path, stack, native):
        path.mkdir(parents=True)
        self.path = path
        self.archive = Archive(path / "objects")
        self.native = native
        self.lock = stack.enter_context(Lines([str(native.with_name("weftlark-lock"))]))
        self.checker = stack.enter_context(Lines([str(native.with_name("weftlark-forecast"))]))
        self.rows, self.batches = [], []
        self.runtime = canonical(
            {
                p.name: self.archive.put(p.read_bytes())
                for p in (
                    native,
                    native.with_name("weftlark-lock"),
                    native.with_name("weftlark-forecast"),
                )
            }
        )

    def engine_sources(self, engine):
        names = ["mechanics.py"]
        if isinstance(engine, PhysX):
            names.append("physx_worker.py")
        return {n: self.archive.put((SOURCE / n).read_bytes()) for n in names}

    def artifacts(self, engine, catalog, memory=None):
        sources = self.engine_sources(engine)
        sources["forecast.py"] = self.archive.put(Path(forecast.__file__).read_bytes())
        spec = method(engine, catalog, sources)
        return dict(
            skill=Path(skill.__file__).read_bytes(),
            monitor=(SOURCE / "episode.py").read_bytes(),
            verifier=(SOURCE / "evidence.py").read_bytes(),
            planner=canonical(
                {
                    "policy": self.archive.put(Path(rehearsal.__file__).read_bytes()),
                    "receiver": self.archive.put((SOURCE.parent / "forecast.py").read_bytes()),
                }
            ),
            model=canonical(spec),
            arbiter=None,
            memory=memory,
        )

    def trial(self, plant, engine, setup, *, plan=True, memory=None, release=None):
        require(plant is not engine, "shared_state")
        require(
            (parse(memory) if memory else None)
            == (asdict(setup.habit) if setup.habit else None),
            "wrong_memory",
        )
        catalog = type(setup.initial)
        config = configuration(catalog.revision)
        behavior = self.artifacts(engine, catalog, memory)
        if release is None:
            release = self.archive.publish(config, behavior)
        scenario = dict(
            fixture=asdict(setup.fixture),
            fault=setup.fault,
            monitor=setup.monitor,
            plan=plan,
            initial=None if plan else setup.initial.name,
            goal=gate.GOAL,
            deadline_ns=gate.DEADLINE_NS,
        )
        environment = dict(
            runtime=self.runtime,
            adapter=Path(gate.__file__).read_bytes(),
            transport=(SOURCE / "transport.py").read_bytes(),
            plant=canonical(
                dict(
                    implementation=describe(plant),
                    source=self.engine_sources(plant),
                )
            ),
            calibration=canonical(asdict(setup.instruments)),
            scenario=canonical(scenario),
        )
        pin = self.archive.prepare(
            release, config, environment, world="simulation", run=setup.run
        )
        checked = self.archive.claim_simulation(pin, behavior | environment)
        require(
            self.lock.request(checked) == dict(error=None, binding_id=pin, release_id=release),
            "lock_disagreement",
        )
        advisor = Advisor(
            self.archive,
            checked,
            RailModel(engine, catalog),
            parse(behavior["model"]),
            self.checker,
        )
        planning = advisor.plan() if plan else None
        if planning:
            require(planning["selected"] is not None, "abstention")
            setup = replace(setup, initial=catalog(planning["selected"]))
        record = run(self.native, plant, setup, peer=ScopedPeer(setup.run), advisor=advisor)
        require(record["events"][0][0]["event"] == config, "wrong_profile")
        audit(record)
        record.update(pin=pin, release=release, planning=planning, batches=advisor.queries)
        self.batches.extend(inspect_forecasts(self.archive, pin, record))
        evidence = self.archive.put(gzip.compress(canonical(record), mtime=0))
        row = dict(
            run=setup.run,
            plant=type(plant).__name__,
            model=type(engine).__name__,
            drag=setup.fixture.drag,
            revision=catalog.revision,
            plans=int(plan),
            requests=record["requests"],
            advice=len(record["changes"]),
            queries=len(advisor.queries),
            local=bool(record["activation"]),
            initial=setup.initial.name,
            final=record["final_program"],
            writes=record["writes"],
            cause=record["result"]["cause"],
            result=record["result"]["outcome"],
            physical=record["truth"]["passed"],
            evidence=evidence,
        )
        self.rows.append(row)
        return record, row

    def compare(self, plant, model):
        for name, drag, catalog, outcome in [
            ("nominal", 8, Program, "success"),
            ("heavy", 45, Program, "success"),
            ("shift", 96, Program, "unknown"),
            ("replan", 96, RecoveryProgram, "success"),
        ]:
            key = f"{type(plant).__name__}.{type(model).__name__}.{name}"
            setup = Experiment(key, Fixture(drag=drag), Sensors(0, 0), catalog("normal"))
            record, row = self.trial(plant, model, setup)
            print(key, row["result"], row["requests"], row["final"], flush=True)
            require(
                row["result"] == outcome and (outcome != "success" or row["physical"]),
                "unexpected_outcome",
            )
            if name == "shift":
                require(
                    record["decisions"][-1]["reason"] == "poor_fit"
                    and row["cause"] == "help_expired",
                    "unjustified_abstention",
                )
            if name == "replan":
                require(
                    row["advice"] == 2 and record["decisions"][-1]["expanded"], "missing_replan"
                )

    def save(self):
        save_table(self.path / "runs.csv", self.rows)
        save_table(self.path / "predictions.csv", self.batches)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--native", type=Path, default=default_adapter())
    parser.add_argument(
        "--physx",
        action="store_true",
        help="include a separate Kit process for cross-engine trials",
    )
    args = parser.parse_args()
    with ExitStack() as stack:
        bench = Bench(args.output, stack, args.native.resolve(strict=True))
        plant, model = MuJoCo(), MuJoCo()
        bench.compare(plant, model)
        if args.physx:
            kit = stack.enter_context(PhysX(args.output / "kit.log"))
            bench.compare(plant, kit)
            bench.compare(kit, model)
        bench.save()


if __name__ == "__main__":
    main()
