"""Tiny process adapter for a user-written feedback law. Python standard library only."""

import hashlib
import json
import sys
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def implementation(script):
    return fingerprint(
        [
            hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (Path(__file__), Path(script))
        ]
    )


def port(description):
    names = "interface revision mode frame unit result on_loss".split()
    return {name: description[name] for name in names} | {"schema": fingerprint(description)}


def serve(script, delay_ns, control):
    config = json.loads(input())
    member, station, epoch = (config[k] for k in ("member", "station", "incarnation"))
    schema = config["axis"]
    offer = dict(
        kind=schema["role"],
        port=port(schema),
        entry="local.step",
        implementation=implementation(script),
        calibration=None,
        selection=None,
        period_ns=schema["period_ns"],
        delay_ns=str(delay_ns),
        rated={"station": ["index", station, station]},
        resources=["motor." + member],
        requires={},
    )
    print(json.dumps(offer), flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        if (
            request.keys() != schema["request"].keys()
            or request["member"] != member
            or request["incarnation"] != epoch
        ):
            raise ValueError("unexpected call")
        delta = control(request["position_mm"], request["goal_mm"])
        print(json.dumps({"request": fingerprint(request), "delta_mm": delta}), flush=True)
