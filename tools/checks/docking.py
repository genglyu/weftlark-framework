"""Emit a frozen challenge stream or audit an offline docking executable."""
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
from random import Random
import subprocess
import sys


def round1():
    rng = Random(772951)
    draw = rng.randint
    for i in range(768):
        # Fix the apparent position, then change the hidden initial offset.
        kind = i % 4
        y = draw(-125, -75)
        a, gain, drag, scale = draw(41, 70), draw(85, 115), draw(50, 95), draw(97, 103)
        delay, start, n = draw(0, 1), draw(16, 39), draw(0, 2)
        impulse, kick = draw(10, 22), rng.choice([-2, -1, 1, 2])
        if kind < 2:
            bias = rng.choice([-6, 6])
            if kind == 0:
                kick = 0
        else:
            # The terminal kick arrives after the final encoder update.
            bias, impulse = draw(-6, 6), 42
            kick = rng.choice([j for j in range(-6, 7) if j])
            if kind == 2:
                delay = 1
            else:
                delay, start = 0, rng.choice([41, 42])
                n = 2 if start == 41 else draw(1, 9)
        yield (y - bias, a, gain, drag, bias, scale, delay, start, n,
               impulse, kick, draw(1, 10_000_000))

    # Pairs with a position error in one run and a speed error in the other.
    for i in range(128):
        y = draw(-125, -75)
        a, gain, drag, scale = draw(41, 70), draw(85, 115), draw(50, 95), draw(97, 103)
        window = (1, draw(16, 39), draw(0, 2)) if i % 2 == 0 else (0, 42, draw(1, 9))
        seed = draw(1, 10_000_000)
        for bias, kick in [(rng.choice([-6, 6]), 0), (0, rng.choice([-4, -3, -2, -1, 1, 2, 3, 4]))]:
            yield (y - bias, a, gain, drag, bias, scale, *window, 42, kick, seed)


def boundary():
    # At tick 39 the impulse alone contributes exactly +/-0.5 mm/tick.
    scales = {2: (96, 101, 106, 109), -2: (97, 99, 106), 1: (93, 101), -1: (92, 94)}
    rng = Random(260201)
    for a in (75, 73, 70, 65, 63, 59, 56, 53):
        for kick in (2, -2, 1, -1):
            for gain in (75, 80, 100, 120):
                scale = rng.choice(scales[kick])
                yield (-60, a, gain, 50, 6, scale, 0, 20, 0, 39 - abs(kick), kick,
                       rng.randint(1, 10_000_000))


def round2():
    yield from boundary()
    for row in boundary():
        yield (*row[:3], 51, *row[4:])
    rng = Random(260202)
    draw = rng.randint
    for i in range(64):
        # Four starts spanning the width of the docking window.
        y, lo, hi = (-64, -70, -60) if i % 2 == 0 else (-146, -150, -140)
        a = rng.choice((50, 75))
        kick = rng.choice((-6, -3, 3, 6) if a == 75 else (-2, -1, 1, 2))
        drag, scale = draw(50, 95), draw(90, 110)
        delay, impulse, seed = draw(0, 3), draw(10, 16), draw(1, 10_000_000)
        for x in (lo, lo + 1, hi - 1, hi):
            yield (x, a, 100, drag, y - x, scale, delay, 19, 0, impulse, kick, seed)

    for _ in range(128):
        y = draw(-125, -75)
        a, gain, drag, scale = draw(43, 75), draw(75, 120), draw(50, 95), draw(90, 110)
        window = draw(0, 3), draw(16, 42), draw(0, 9)
        seed = draw(1, 10_000_000)
        for bias in (0, 6):
            yield (y - bias, a, gain, drag, bias, scale, *window, 25, 0, seed)

    for i in range(128):
        x, bias = rng.choice(((-60, 6), (-150, -6), (-61, 5), (-148, -6)))
        a, gain, drag, scale = draw(44, 75), draw(80, 120), draw(50, 95), draw(90, 110)
        window = (draw(1, 3), 22, 0) if i % 2 == 0 else (0, 42, draw(1, 9))
        seed = draw(1, 10_000_000)
        for kick in (0, rng.choice((-6, -4, -2, -1, 1, 2, 4, 6))):
            yield (x, a, gain, drag, bias, scale, *window, 42, kick, seed)


STREAMS = {
    "round1": (round1, "92271751a4c52c208cf9e1bd84b9bc78f1e6c63b2394cb90d2898a36c419fd7a"),
    "round2": (round2, "1e2ebc4e62e1d15d56b216aadea069d53cd4eff18963d939e3c37fda072b3709"),
}

GROUPS = {
    "practice": (("dev_normal", 256), ("dev_stress", 256)),
    "round1": (("round1", 1024),),
    "round2": (("round2", 1024),),
    "holdout": (("normal", 1024), ("stress", 1024), ("shift", 1024)),
}
HEADER = ("group,id,actor,truth,max_x,max_v,effort,last_drive,final_x,final_v,"
          "j0,j1,j2,commands\n").encode("ascii")
CASES_SHA256 = "7d38f8d79f659b4ad56507a1f486ea20a129e6f7ffc6d0bea80bf17c1e7b3588"


def stream(name):
    generate, expected = STREAMS[name]
    data = "".join(",".join(map(str, row)) + "\n" for row in generate()).encode("ascii")
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"{name}: input stream changed, check generator and Python version")
    return data


def audit(executable):
    """Recount all cells from replayed decisions. Retain only an aggregate digest."""
    directory = Path(__file__).resolve().parents[2] / "docs/validation/docking"
    totals, changes = {}, Counter()
    raw = sha256()
    for mode, groups in GROUPS.items():
        data = stream(mode) if mode in STREAMS else b""
        result = subprocess.run([executable, "--" + mode, "--cases"], input=data,
                                stdout=subprocess.PIPE, check=True, timeout=300)
        lines = result.stdout.splitlines(keepends=True)
        if not lines or lines[0] != HEADER or len(lines) != 1 + 3 * sum(n for _, n in groups):
            raise ValueError(f"{mode}: unexpected header or number of records")
        raw.update(result.stdout if mode == "practice" else b"".join(lines[1:]))
        cases = {}
        expected = ((g, i, a) for g, n in groups for i in range(n) for a in range(3))
        rows = csv.DictReader(line.decode("ascii") for line in lines)
        for key, row in zip(expected, rows, strict=True):
            group, start, actor = row["group"], int(row["id"]), int(row["actor"])
            if (group, start, actor) != key:
                raise ValueError(f"{mode}: expected {key}, got {(group, start, actor)}")
            ok = float(row["max_x"]) <= 5 and float(row["max_v"]) <= 0.5
            actions = list(map(int, row["commands"].split("|")))
            effort = sum(map(abs, actions))
            last = max((i for i, v in enumerate(actions, 1) if v), default=0)
            if (ok != bool(int(row["truth"])) or len(actions) != 36
                    or effort != int(row["effort"]) or last != int(row["last_drive"])):
                raise ValueError(f"invalid trajectory at {group} {start} {actor}")
            own = cases.setdefault((group, start), {})
            for judge in range(3):
                label = ("ok_" if ok else "bad_") + row[f"j{judge}"].lower()
                counts = totals.setdefault((group, actor, judge), Counter())
                counts.update({"n": 1, label: 1, "effort_sum": effort, "last_drive_sum": last})
                if judge == actor:
                    own[actor] = label
        for (group, _), own in cases.items():
            for i, j in [(0, 1), (1, 2), (0, 2)]:
                changes[group, i, j, own[i], own[j]] += 1

    with (directory / "matrix.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = row.pop("group"), int(row.pop("actor")), int(row.pop("judge"))
            if totals.pop(key) != Counter({k: int(v) for k, v in row.items()}):
                raise ValueError(f"matrix mismatch at {key}")
    with (directory / "transitions.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = row["group"], int(row["old"]), int(row["new"]), row["from"], row["to"]
            if changes.pop(key) != int(row["n"]):
                raise ValueError(f"transition mismatch at {key}")
    if totals or changes:
        raise ValueError("unexpected results beyond the archived groups")
    if raw.hexdigest() != CASES_SHA256:
        raise ValueError(f"case bytes differ ({raw.hexdigest()}), compare --cases and toolchains")
    witnesses = subprocess.check_output([executable, "--witnesses"], timeout=300)
    if witnesses.splitlines() != (directory / "witness-summary.csv").read_bytes().splitlines():
        raise ValueError("witness counts differ from the archived strata")
    print("Matched the action/verifier tables, same-start transitions and witness counts.")
    print(f"Cases SHA-256 {raw.hexdigest()}")


def audit_station(executable):
    """Check the frozen per-start decisions, cost, transitions and no-sensor control."""
    directory = Path(__file__).resolve().parents[2] / "docs/validation/docking"
    decisions, control = sha256(), sha256()
    cells, changes = {}, Counter()
    for mode in (*GROUPS, "fresh"):
        data = stream(mode) if mode in STREAMS else b""
        for option, digest in (("--cases", decisions), ("--recheck", control)):
            result = subprocess.check_output([executable, "--station", mode, option],
                                             input=data, timeout=300)
            digest.update(result if mode == "practice" else result.partition(b"\n")[2])
            if option == "--recheck":
                continue
            for row in csv.DictReader(result.decode("ascii").splitlines()):
                key = row["group"], row["mode"]
                truth, old, new = row["truth"], row["old"], row["new"]
                valid = sum(bool(row[f"s{tick}"]) for tick in range(38, 43))
                grade = ("ok_" if truth == "1" else "bad_") + new.lower()
                counts = cells.setdefault(key, Counter())
                counts.update({"n": 1, "attempts": int(row["attempts"]), "valid": valid, grade: 1})
                changes[(*key, truth, old, new)] += 1
    with (directory / "station-counts.csv").open(encoding="ascii") as handle:
        for row in csv.DictReader(handle):
            key = row.pop("group"), row.pop("mode")
            if cells.pop(key) != Counter({k: int(v) for k, v in row.items()}):
                raise ValueError(f"station counts differ for {key}")
    with (directory / "station-transitions.csv").open(encoding="ascii") as handle:
        for row in csv.DictReader(handle):
            key = tuple(row[k] for k in ("group", "mode", "truth", "old", "new"))
            if changes.pop(key) != int(row["n"]):
                raise ValueError(f"station transition differs for {key}")
    if cells or changes:
        raise ValueError("unexpected station groups or transitions")
    if decisions.hexdigest() != "367f31d686e9851c5607fbe60d4eab02bd6cf42ad6aeacc068b48855adffe5d1":
        raise ValueError(f"station decisions differ ({decisions.hexdigest()})")
    if control.hexdigest() != "7fcb1ccdcf290ec66ff8181e781073995b2cd041559a2ae7eff49fa1ae490799":
        raise ValueError(f"camera-only control differs ({control.hexdigest()})")
    print("Matched 87,040 station decisions, both tables and 8,704 camera-only controls.")


def sweep(executable):
    """Report robust coverage per start, without pooling correlated error variants."""
    digest = sha256()
    for cohort in ("holdout", "fresh"):
        data = subprocess.check_output([executable, "--station", cohort, "--sweep"], timeout=300)
        digest.update(data if cohort == "holdout" else data.partition(b"\n")[2])
        robust = mixed = unresolved = 0
        for row in csv.DictReader(data.decode("ascii").splitlines()):
            p, f, u = (int(row[k]) for k in ("pass", "fail", "unknown"))
            if (p + f + u != 243 or (p if row["truth"] == "0" else f)
                    or (row["old"] != "Unknown" and u)):
                raise ValueError(f"unexpected error sweep result {row}")
            if row["old"] == "Unknown":
                robust += u == 0
                mixed += 0 < u < 243
                unresolved += u == 243
        print(f"{cohort} prior unknowns: all resolved {robust}, mixed {mixed}, none {unresolved}")
    if digest.hexdigest() != "2d34fef0fa8a34f1465a6bee9b7801320999cc1b9bd2d454480d708b61088ec9":
        raise ValueError(f"station error sweep differs ({digest.hexdigest()})")


def audit_probe(executable):
    """Recreate the independent referee's records in original launch order."""
    strict, extended, queue = sha256(), sha256(), sha256()
    for mode in (*GROUPS, "fresh", "native"):
        data = stream(mode) if mode in STREAMS else b""
        for option, digest in (("--cases", strict), ("--extended", extended), ("--queue", queue)):
            result = subprocess.check_output([executable, "--probe", mode, option],
                                             input=data, timeout=300)
            digest.update(result if mode == "practice" else result.partition(b"\n")[2])
    focus = subprocess.check_output([executable, "--probe", "focused", "--cases"], timeout=300)
    for name, got, expected in (
        ("original interface", strict, "3de0799825dca860323b26104d32d002cc62aef591aa40e682c8e91766f1b913"),
        ("extra inputs", extended, "c7cdde0beaacd62834a0e9f93660a64b48252495ffe2f59006a85b22831f2117"),
        ("delayed arrivals", queue, "ced727c8d2b44b00454bbcdc605296a2611168547a27a9b6f762788452e4e189"),
        ("focused", sha256(focus), "609d9eb0adf45b09f6e1b33ca3ce28b6e8845423032662aaed24513768981f8f"),
    ):
        if got.hexdigest() != expected:
            raise ValueError(f"{name} differs ({got.hexdigest()}), compare CSV and toolchains")
    path = Path(__file__).resolve().parents[2] / "docs/validation/docking/probe-twins.csv"
    report = subprocess.check_output([executable, "--probe", "holdout", "--twins"],
                                     input=path.read_bytes(), text=False, timeout=300)
    if report.splitlines() != [b"strict same_seed=1899 bounded_only=8",
                               b"combined same_seed=23 bounded_only=13"]:
        raise ValueError(f"opposite outcomes differ: {report!r}")
    print("Matched 11,776 pairs, 471,040 conditional answers, 82,432 delivery prefixes, "
          "3,072 stress pairs and 1,943 opposite outcomes.")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--audit-probe":
        audit_probe(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "--audit-sweep":
        sweep(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "--audit-station":
        audit_station(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "--audit":
        audit(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) != 2 or sys.argv[1] not in STREAMS:
        sys.exit("usage: python3 -B tools/checks/docking.py round1|round2|(--audit|--audit-station|--audit-sweep|--audit-probe) EXECUTABLE")
    sys.stdout.buffer.write(stream(sys.argv[1]))
