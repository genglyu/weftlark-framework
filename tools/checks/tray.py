"""Check paired tray outcomes. --full additionally compares the referee's raw CSV hashes."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

CHECKSUMS = Path(__file__).resolve().parents[2] / "docs/validation/tray/runs.sha256"
SCENES = "same camera swap fixture silent later label loss budget".split()
MODES = "cold solo shared frozen stale scan spend lazy once defer".split()


def require(ok, where):
    if not ok:
        raise ValueError(f"unexpected tray result at {where}")


def verify(text, batch):
    rows = {}
    for row in csv.DictReader(text.splitlines()):
        key = (row.pop("candidate"), int(row.pop("budget")), row.pop("scene"), row.pop("mode"))
        require(key not in rows, (batch, key))
        rows[key] = {k: int(v) for k, v in row.items()}
    require(len(rows) == 360, batch)
    for agent in "ab":
        for budget in (6, 15):
            for scene in SCENES:
                group = {m: rows[agent, budget, scene, m] for m in MODES}
                for mode, r in group.items():
                    key = batch, agent, budget, scene, mode
                    require(r["n"] == 9216 == r["possible"] + r["insufficient"] + r["expensive"], key)
                    require(r["success"] + r["early"] + r["spent"] == r["possible"], key)
                    require(r["mentor"] + r["tx"] + r["work"] == r["total"], key)
                    if mode in ("once", "defer", "shared"):
                        base = group["solo" if mode == "shared" else "shared"]
                        require(r["success"] == base["success"] + r["gained"] - r["lost"], key)
                        if mode != "shared":
                            require(r["lost"] == 0 and r["tx"] == base["tx"], key)
                    if mode in ("solo", "shared"):
                        require(r["extra_calls"] == 3 * (9216 - r["success"]), key)
                if scene == "same":
                    require(group["shared"]["success"] == group["shared"]["possible"], key)
                    require(group["shared"]["choose"] < group["solo"]["choose"], key)
                    if batch == "original" and budget == 6:
                        for method, success, work in (("scan", 2208, 72432), ("spend", 2208, 83328),
                                                      ("lazy", 0, 36864)):
                            require((group[method]["success"], group[method]["work"]) == (success, work),
                                    (batch, agent, method))
                if scene == "silent":
                    expected = 48 if (batch, agent, budget) == ("replicate", "b", 15) else 0
                    require(group["shared"]["recovered"] == expected, key)
    if batch == "original":
        with CHECKSUMS.with_name("compute.csv").open() as stream:
            controls = list(csv.DictReader(stream))
        require(len(controls) == 16, "frozen computation controls")
        for control in controls:
            key = control["candidate"], int(control["budget"]), control["scene"], control["mode"]
            r = rows[key]
            require(r["choose"] == int(control["calls"]) == r["n"] + int(control["inspections"]), key)
            require(r["extra_calls"] == int(control["extra_calls"]) and control["changed"] == "0", key)
            require(int(control["extra_entries"]) * 63 == int(control["extra_subsets"]), key)
    # Paired controls with the same physical change, including the two budgets.
    targets = {
        "original": [(1920, 1293, 1194), (3072, 2130, 1815),
                     (1920, 1458, 1320), (3072, 2421, 2028)],
        "replicate": [(2064, 1380, 1272), (3072, 2052, 1761),
                      (2064, 1593, 1426), (3072, 2379, 1982)],
    }
    for (agent, budget), expected in zip([("a", 6), ("a", 15), ("b", 6), ("b", 15)], targets[batch]):
        actual = (rows[agent, budget, "fixture", "shared"]["restored"],
                  rows[agent, budget, "silent", "once"]["recovered"],
                  rows[agent, budget, "silent", "defer"]["recovered"])
        require(expected == actual, (batch, agent, budget, expected, actual))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tray", type=Path)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    exe = args.tray.resolve()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        for batch, flags in [("original", []), ("replicate", ["--replicate"])]:
            if args.full:
                flags += ["--export", work / batch]
            verify(subprocess.check_output([exe, *flags], text=True, timeout=180), batch)
            print(f"{batch} passed 360 paired summaries")
        if args.full:
            (work / "practice.csv").write_bytes(subprocess.check_output([exe, "--practice"]))
            entries = CHECKSUMS.read_text().splitlines()
            require(len(entries) == 21, "referee manifest")
            for line in entries:
                expected, name = line.split()
                digest = sha256()
                with (work / name).open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1 << 20), b""):
                        digest.update(chunk)
                require(digest.hexdigest() == expected, name)
            print("21 referee CSV files matched")


if __name__ == "__main__":
    main()
