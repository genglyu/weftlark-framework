"""Generate the offline step comparison from the two small, checked-in reports."""

import argparse
import json
from pathlib import Path

from examples.program_audit import AXES, FILES, POSES, RANGES

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/validation/programs"


def compact(edges, audit):
    if audit["sha256"] != FILES or edges["boundary_cases"] != POSES * 8:
        raise ValueError("incomplete or unrelated review")
    cohort = audit["cohorts"]["new"]
    pairs = cohort["retuning"]
    counts = {k: pairs[k] for k in ("both_pass", "gained", "lost", "both_fail")}
    if (
        (cohort["first"], cohort["n"]) != RANGES["new"]
        or sum(counts.values()) != cohort["n"]
        or counts["both_pass"] + counts["lost"] != cohort["passed"]["thick"]
        or counts["both_pass"] + counts["gained"] != cohort["passed"]["adjusted"]
    ):
        raise ValueError("unmatched trial counts")
    data = {"default": edges["limit_mrad"], "paired": dict(n=cohort["n"], **counts)}
    for mode, key in (
        ("cyclic", "max_cyclic_step_mrad"),
        ("from_zero", "max_initial_from_zero_mrad"),
    ):
        versions = []
        for name, program in (("365b.py", "base"), ("365b-thick.py", "adjusted")):
            results = edges["groups"][name + "/" + mode]
            values = results["boundaries"]
            rows = [[r["minimum_mrad"], *r["axes"]] for r in values]
            if (
                [r["target"] for r in values] != list(range(1, POSES + 1))
                or not all(700 <= r[0] <= 1800 and len(r) > 1 for r in rows)
                or not all(1 <= a <= AXES for r in rows for a in r[1:])
                or max(r[0] for r in rows) != audit["integer_schedule"][program][key]
                or sum(r[0] <= data["default"] for r in rows) != results["accepted"]
            ):
                raise ValueError("step report does not match the static audit")
            versions.append(rows)
        data[mode] = list(zip(*versions, strict=True))
    return data


def fragment():
    data = compact(*(json.loads((DOC / k).read_text()) for k in ("edges.json", "audit.json")))
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    template = (ROOT / "tools/step_limits.html").read_text(encoding="utf-8")
    if template.count("<!--LIMITS-->") != 1:
        raise ValueError("missing comparison template")
    return template.replace("<!--LIMITS-->", payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    page = (ROOT / "tools/step_limits_page.html").read_text(encoding="utf-8")
    result = page.replace("<!--REVIEW-->", fragment())
    with args.output.open("x", encoding="utf-8") as f:
        f.write(result)
