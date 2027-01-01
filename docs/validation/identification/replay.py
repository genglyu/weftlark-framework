"""Compare the slide adapter and both Identification 1 receivers offline."""
import collections
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
KEYS = {"robot", "fit", "witness", "params", "predictions"}
SAMPLE_IDS = (0, 36, 44, 48, 52)
EXPECTED = ("compare", "review", "observe", "observe", "review")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "duplicate key")
        return result

    def invalid(_):
        raise ValueError("non-integer number")

    return json.loads(raw, object_pairs_hook=unique, parse_float=invalid, parse_constant=invalid)


def read_lines(path):
    return [load(line) for line in path.read_text().splitlines()]


def subset(e):
    return {k: e[k] for k in KEYS}


def encode(values):
    return "".join(json.dumps(v, sort_keys=True, separators=(",", ":")) + "\n" for v in values)


def invoke(args, values):
    p = subprocess.run(args, input=encode(values), capture_output=True, text=True, check=True)
    rows = [load(line) for line in p.stdout.splitlines()]
    require(len(rows) == len(values), "subprocess row count")
    return rows


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit("usage: replay.py TARGET_RELEASE [RESULT_DIRECTORY]")
    samples = read_lines(HERE / "readings.ndjson")
    require(len(samples) == 5 and all(set(s) == KEYS and s["robot"] == f"new.{i}"
                                      for s, i in zip(samples, SAMPLE_IDS)), "sample schema")
    if len(sys.argv) == 3:
        source = read_lines(Path(sys.argv[2]) / "episodes.jsonl")
        require(len(source) == 56 and all(e["robot"] == f"new.{i}" for i, e in enumerate(source)),
                "source count or identity")
        require(samples == [subset(source[i]) for i in SAMPLE_IDS], "sample source mismatch")
        samples = [subset(e) for e in source]
    target = Path(sys.argv[1]).resolve()
    packets = invoke([str(target / "examples/identify_slide")], samples)
    answers = invoke([str(target / "weftlark-identify")], packets)
    reference = invoke([sys.executable, "-IB", str(ROOT / "protocol/checks/test_identification.py"), "--stdin"], packets)
    require(answers == reference, "Rust/Python disagreement")
    indices = SAMPLE_IDS if len(samples) == 56 else range(5)
    require(all(answers[i]["next"] == expected for i, expected in zip(indices, EXPECTED)),
            "unexpected sample decisions")
    if len(samples) == 56:
        require([a["next"] for a in answers] ==
                ["compare"]*36 + ["review"]*8 + ["observe"]*8 + ["review"]*4,
                "unexpected full-run decisions")
    counts = collections.Counter((a["next"], a["reason"]) for a in answers)
    digest = hashlib.sha256(encode(packets + answers).encode()).hexdigest()
    print(f"{len(answers)} packets agree")
    for (next_, reason), count in sorted(counts.items()):
        print(f"{next_} {reason}: {count}")
    print(f"sha256 {digest}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"replay failed: {exc}")
