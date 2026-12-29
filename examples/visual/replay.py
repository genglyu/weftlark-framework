"""From fresh MuJoCo state, compare archived images, replies, writes and outcomes.

No SDK, author code or online model is invoked for the forward dynamics check.
Requires the same rendering environment as the recorded run.
"""

import argparse
import io
import json
import math
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from weftlark.lock import Archive, parse, require

from . import arm, exchange


def inspect(store, row):
    record = parse(store.read(row["evidence"]))
    require(record["row"] == {k: row[k] for k in record["row"]}, "changed_row")
    pin = row["pin"]
    binding = parse(store.read(pin))
    release = parse(store.read(row["release"]))
    objects = release["artifacts"] | binding["artifacts"]
    store.inspect(pin, {k: store.read(v) if v else None for k, v in objects.items()})
    initial, expected_xml = arm.fixture(row.get("condition", "normal"), row.get("fixture_seed"))
    require(
        binding["run"] == row["run"]
        and binding["world"] == "simulation"
        and binding["release_id"] == row["release"]
        and binding["configure"] == arm.configure(initial),
        "wrong_binding",
    )
    plant = parse(store.read(objects["plant"]))
    xml = store.read(plant["xml"]).decode()
    scene = parse(store.read(objects["scenario"]))
    require(
        plant["mujoco"] == mujoco.__version__
        and scene["seed"] == row["seed"]
        and scene["moved"] == row["moved"]
        and scene["positions"] == arm.targets(row["seed"])
        and scene["source"] == row["source"]
        and row.get("condition", "normal") == scene.get("condition", "normal")
        and row.get("fixture_seed") == scene.get("fixture_seed")
        and xml == expected_xml,
        "wrong_plant",
    )
    for name in ("adapter", "transport"):
        for object_id in parse(store.read(objects[name])).values():
            store.read(object_id)
    for name in ("evaluator", "host"):
        store.read(plant[name])
    return record, scene, initial, xml


def verify(store, row):
    record, scene, q, xml = inspect(store, row)
    pin = row["pin"]
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    data.qpos[:] = data.ctrl[:] = [v / 1000 for v in q]
    data.mocap_pos[0] = scene["positions"][0]
    frames, log = record["frames"], iter(record["log"])
    require(len(frames) == row["commands"] + len(row["asks"]) <= arm.LIMIT, "wrong_count")
    require(
        len(record["history"]) == row["commands"] and record["history"][-2:] == row["tail"],
        "wrong_history",
    )

    def check(op, tick, **values):
        event = next(log, {})
        expected = dict(op=op, now=tick * arm.PERIOD, pin=pin, **values)
        require(all(event.get(k) == v for k, v in expected.items()), "wrong_" + op)
        return event

    check("delegate", 0, task="reach", goal="align", generation=1)
    asked, finished = False, False
    decisions = []
    with mujoco.Renderer(model, 480, 512) as renderer:
        for i, frame in enumerate(frames):
            require(not asked and not finished, "resurrected")
            if scene["moved"] and i == 2:
                data.mocap_pos[0] = scene["positions"][1]
            mujoco.mj_forward(model, data)
            check(
                "observe",
                i,
                sample=i + 1,
                sampled_ns=i * arm.PERIOD,
                clear=True,
                error_ns=0,
                values=[round(round(float(x), 5) * 1e6) for x in data.qpos],
            )
            view = frame["view"]
            png = store.read(view["rgb"])
            require(exchange.expose(pin, i, q, png) == view, "wrong_view")
            renderer.update_scene(data, camera=arm.CAMERA)
            with Image.open(io.BytesIO(png)) as image:
                require(
                    image.mode == "RGB" and np.array_equal(renderer.render(), image),
                    "wrong_pixels",
                )
            raw = store.read(frame["reply"]) if frame["reply"] else None
            require(
                type(frame["elapsed_ns"]) is int and frame["elapsed_ns"] >= 0, "wrong_latency"
            )
            try:
                q, finished = exchange.resolve(
                    raw,
                    view["frame"],
                    q,
                    elapsed_ns=frame["elapsed_ns"],
                    timeout_ns=scene["timeout"] * 10**9,
                )
            except ValueError as err:
                require([str(err)] == row["asks"] == [frame["ask"]], "wrong_refusal")
                check("ask", i, reason=str(err), request=1)
                asked = True
                continue
            require("ask" not in frame, "spurious_ask")
            decisions.append(parse(raw))
            values = [v * 1000 for v in q]
            check(
                "propose",
                i,
                seq=i + 1,
                sample=i + 1,
                values=values,
                expires_ns=(i + 2) * arm.PERIOD,
            )
            check("commit", i, seq=i + 1, values=values, ends_ns=(i + 1) * arm.PERIOD)
            check("ack", i, seq=i + 1)
            data.ctrl[:] = [v / 1e6 for v in values]
            mujoco.mj_step(model, data, nstep=125)
            mujoco.mj_forward(model, data)
            truth = record["history"][i]
            error = 1000 * np.linalg.norm(
                data.site("R_tip_center").xpos[:2] - data.mocap_pos[0, :2]
            )
            rate = np.max(np.abs(data.qvel))
            require(
                abs(error - truth["error_mm"]) < 1e-8
                and abs(rate - truth["speed_rad_s"]) < 1e-9
                and math.isclose(data.time, (i + 1) * arm.PERIOD * 1e-9),
                "wrong_dynamics",
            )
    count = len(decisions)
    require(
        count == row["commands"]
        and asked == bool(row["asks"])
        and (asked or finished or count == arm.LIMIT),
        "unexplained_exit",
    )
    check("finish", count)
    check("effect", count, sampled_ns=count * arm.PERIOD, proof=1, exited=True)
    grade = arm.score(record["history"], completed=not asked, moved=scene["moved"])
    if count:
        check(
            "verify",
            count,
            target=grade,
            history="unknown" if asked else "pass",
            constraints="pass",
        )
    outcome = {"pass": "success", "fail": "failure", "unknown": "unknown"}[grade]
    check("exit", count, outcome=outcome)
    require(row["result"] == outcome and next(log, None) is None, "wrong_exit")
    return record, decisions


def interactive(directory):
    store = Archive(directory / "objects")
    row = parse((directory / "result.json").read_bytes())
    record, decisions = verify(store, row)
    wall = [f["elapsed_ns"] / 1e9 for f in record["frames"]]
    summary = dict(
        run=row["run"],
        seed=row["seed"],
        forward_checked=len(decisions),
        result=row["result"],
        tail=row["tail"],
        reply_s=[round(x, 3) for x in wall],
        total_reply_s=round(sum(wall), 3),
    )
    forecasts = directory / "forecasts.json"
    if forecasts.is_file():
        # Score only single-point predictions that have a subsequent camera frame.
        from .aim import markers

        errors = []
        frames = record["frames"]
        predictions = parse(forecasts.read_bytes())
        for i, (decision, entry) in enumerate(zip(decisions, predictions, strict=True)):
            require(decision == {k: entry[k] for k in decision}, "unbound_forecast")
            points = entry["forecast_tip_px"]
            if len(points) == 1 and i + 1 < len(frames):
                tip = markers(store.read(frames[i + 1]["view"]["rgb"]))[2]
                errors.append(round(math.dist(points[0], (tip.real, -tip.imag)), 3))
        summary["single_forecast_errors_px"] = errors
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(interactive(parser.parse_args().directory), indent=2))
