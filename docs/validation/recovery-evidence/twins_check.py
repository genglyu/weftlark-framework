"""Check the frozen twin examples with actual historical measurements and Rust."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from twins import ROOT, VIEWS, step

DEFAULT = ROOT / "build/recovery-api-check/release/examples/recover_evidence"


def band(value):
    return [round(value["mu_low"] * 1_000_000), round(value["mu_high"] * 1_000_000)]


def capture(mu, decay, cliff):
    w = {
        "x": 100,
        "tool": 100,
        "mu": mu,
        "decay": decay,
        "cliff": cliff,
        "held": False,
        "lifted": False,
        "force": 0,
        "placed": False,
        "tick": 0,
        "budget": 37,
        "last": "no_lift",
    }
    for action in ({"op": "approach", "x": 100}, {"op": "grasp", "force": 8}, {"op": "lift"}):
        assert step(w, action)["status"] == "ok"
    # These are real additional simulated reads before the first carry.
    earlier = {}
    for view in ("surface", "pose"):
        r = step(w, {"op": "observe", "view": view})
        earlier[view] = {"value": r["value"], "tick": w["tick"]}
    assert step(w, {"op": "carry", "x": 180, "speed": 180})["status"] == "dropped"
    assert w["x"] == 136
    current = {}
    for view in VIEWS:
        r = step(w, {"op": "observe", "view": view})
        current[view] = {"value": r["value"], "tick": w["tick"]}
    s = current["surface"]["value"]
    payload = {
        "method": "3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718",
        "model": True,
        "x": current["pose"]["value"]["x"],
        "offset": s["offset"],
        "limit": s["max_force"],
        "stiffness": round(s["stiffness"] * 1000),
        "mu": band(s),
        "station": 180,
        "prior": {"x": earlier["pose"]["value"]["x"], "mu": band(earlier["surface"]["value"])},
    }
    return payload, earlier, current, w["budget"]


def call(binary, payload):
    p = subprocess.run(
        [str(binary.resolve())],
        input=json.dumps(payload) + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
    return json.loads(p.stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rust", type=Path, default=DEFAULT)
    ap.add_argument("--output", type=Path, default=Path(__file__).with_name("twins_check.json"))
    args = ap.parse_args()
    report = {}
    for label, specs in (
        ("constant_decay", ((0.625, 0, None), (0.90625, 1 / 128, None))),
        ("unobserved_cliff", ((0.625, 0, None), (0.625, 0, "cliff"))),
    ):
        rows = []
        for mu, decay, cliff in specs:
            payload, earlier, current, budget = capture(mu, decay, cliff)
            no_prior = dict(payload, prior=None)
            no_model = dict(payload, model=False)
            rows.append(
                {
                    "initial_mu": mu,
                    "decay": decay,
                    "cliff": cliff,
                    "earlier": earlier,
                    "current": current,
                    "budget_after_reads": budget,
                    "payload": payload,
                    "with_prior": call(args.rust, payload),
                    "without_prior": call(args.rust, no_prior),
                    "model_withdrawn": call(args.rust, no_model),
                }
            )
        assert rows[0]["current"] == rows[1]["current"]
        if label == "unobserved_cliff":
            assert rows[0]["earlier"] == rows[1]["earlier"]
            assert rows[0]["with_prior"] == rows[1]["with_prior"]
            assert rows[1]["with_prior"]["grade"] == "pass"
            assert rows[1]["model_withdrawn"]["grade"] == "unknown"
        else:
            assert rows[0]["with_prior"]["grade"] == "pass"
            assert rows[1]["with_prior"]["grade"] != "pass"
            assert rows[0]["without_prior"] == rows[1]["without_prior"]
        report[label] = rows
    report["scope"] = (
        "Synthetic additional reads cost 2 before first carry and 6 after drop. "
        "Earlier readings are historical, not fresh observations. The cliff "
        "violates the fixed-rate assumption; a pass under a false declaration "
        "does not establish coverage. See twins.json for physical outcomes."
    )
    report["reproduce"] = (
        "python3 -B docs/validation/recovery-evidence/twins_check.py "
        "--rust build/recovery-api-check/release/examples/recover_evidence"
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
