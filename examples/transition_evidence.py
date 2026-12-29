"""Read-only cross-project checks. No synthetic grants or retagged old events."""

import argparse
import csv
import io
import json
import subprocess
from collections import Counter
from pathlib import Path

from weftlark.lock import digest, require

HAND = "b94947273001cb6c9b3616cb2e40c3b969208f85"
AGV = "987d63e61e0561219b51bc2142e860703145d482"
PLACEMENT = "df7ab35f3f2a84ae6cae0c5a5fcf00f362072ef7"
CONTACT = "3de1a1dd216cb89cb4b066a0fd5f788109fbc27e"


class Sources:
    def __init__(self, root):
        self.root = root
        self.files = {}

    def read(self, path):
        data = (self.root / path).read_bytes()
        self.files[path] = digest(data)
        return data

    def hand(self, name):
        path = "reports/pen/" + name + ".csv"
        data = subprocess.check_output(
            ["git", "-C", self.root / "Astra-hand", "show", HAND + ":" + path]
        )
        self.files["Astra-hand/" + path] = digest(data)
        return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


def index(rows, keys, n):
    unique = {tuple(r[k] for k in keys): r for r in rows}
    require(len(rows) == len(unique) == n, "duplicate or incomplete sample")
    return unique


def hand(s):
    frames = [
        r
        for r in s.hand("thumb_inspect/body")
        if (r["look"], r["lift"], r["ms"]) == ("0", "0", "1700")
    ]
    index(frames, ("seed", "held"), 192)
    support = Counter((r["held"], r["support"]) for r in frames)
    require(support == {("1", "1"): 96, ("0", "0"): 96}, "incorrect support count")
    modes = ("still_request", "request")

    def selected(file):
        return index(
            [
                r
                for r in s.hand("thumb_reseat/" + file)
                if r["set"] == "fresh" and r["policy"] in modes
            ],
            ("seed", "policy"),
            320,
        )

    base, half = selected("wrist"), selected("half")
    frozen = index(s.hand("thumb_reseat/replay"), ("seed", "policy", "substeps"), 960)
    seeds = {k for k, _ in base}
    require(base.keys() == half.keys() and len(seeds) == 160, "unpaired hand trials")
    for key, row in base.items():
        for level in ("1", "2", "4"):
            same = frozen[(*key, level)]
            require(
                all(same[k] == row[k] for k in ("move", "launch")), "changed high-level choice"
            )
        require(row["passed"] == frozen[(*key, "1")]["passed"], "replay differs")
    counts = {}
    for mode in modes:

        def passed(table, *suffix, mode=mode):
            return {k for k in seeds if table[(k, mode, *suffix)]["passed"] == "1"}

        reference = passed(base)
        counts[mode] = dict(
            selected_at_step=[len(reference), len(passed(half))],
            frozen_at_1ms=[len(passed(frozen, n)) for n in ("1", "2", "4")],
            retained_at_025ms=len(reference & passed(frozen, "4")),
        )
    return dict(
        revision=HAND,
        support_at_1700ms=dict(held=96, unsupported=96),
        paired_seeds=len(seeds),
        strategies=counts,
    )


def agv(s):
    result = {}
    for case in ("revoke", "receipt_lost"):
        root = f"SLAM-test/outputs/industrial_fleet_HO8Bf4/cell-final/{case}/"
        summary = json.loads(s.read(root + "summary.json"))
        events = [
            e
            for e in map(json.loads, s.read(root + "events.jsonl").splitlines())
            if e.get("phase") == "transfer" and e.get("order") == "cnc1.1"
        ]
        require(
            summary["simulation_only"]
            and summary["status"] == "held"
            and summary["retained"]["handoff"] == "cnc1.1",
            "lost custody",
        )
        require(
            len({e["grant"] for e in events}) == 1
            and {e["run"] for e in events} == {summary["run"]},
            "wrong grant",
        )
        sequence = [e["kind"] for e in events]
        owner = summary["final_inventory"]["boxes"]["cnc1"]["owner"]
        if case == "revoke":
            require(
                sequence == ["reserve", "revocation", "held"] and owner == "A",
                "issued after revoke",
            )
        else:
            require(
                sequence == ["reserve", "commit", "receipt", "held", "effect"]
                and events[2]["observed"] is None
                and events[-1]["inventory"]["boxes"]["cnc1"]["owner"] == owner == "B",
                "wrong receipt interpretation",
            )
        require(
            next(e for e in events if e["kind"] == "held")["outcome"] == "unknown",
            "unsupported conclusion",
        )
        result[case] = dict(
            events=[[e["kind"], e["tick"]] for e in events],
            inventory=owner,
            release="held",
            outcome="unknown",
        )
    return dict(reference=AGV, transfer=result)


def ambac(s):
    root = "AMBAC/.local-study/weftlark/"
    runs = json.loads(s.read(root + "locomotion-3/runs.json"))
    require(len(runs) == 65, "wrong placement batch")
    grouped = {}
    for r in runs:
        trial = r["trial"]
        if trial["group"] == "placement":
            require(r["writes"] == r["acknowledgements"], "missing receipt")
            key = (trial["name"], trial["time"], trial["side"], trial["step_us"])
            methods = grouped.setdefault(key, {})
            require(trial["mode"] not in methods, "duplicate placement")
            methods[trial["mode"]] = r
    require(
        len(grouped) == 24 and all(set(g) == {"shared", "sensed"} for g in grouped.values()),
        "incomplete pairs",
    )
    counts = {}
    for step in (500, 250):
        pairs = [g for key, g in grouped.items() if key[-1] == step]
        require(len(pairs) == 12, "wrong denominator")
        counts[step] = {
            mode: dict(Counter(g[mode]["outcome"] for g in pairs))
            for mode in ("shared", "sensed")
        }
    interrupted = [g["shared"] for g in grouped.values() if g["shared"]["outcome"] == "unknown"]
    require(all(r["cause"] in ("revoked", "vetoed") for r in interrupted), "unknown cause")
    contacts = json.loads(s.read(root + "contact-dense-20270116/runs.json"))
    index(contacts, ("group", "method", "factor"), 576)
    noisy = [r for r in contacts if r["factor"] == 10]
    require(len({r["group"] for r in noisy}) == 64 and len(noisy) == 192, "wrong noisy group")
    contact = {
        mode: dict(Counter(r["outcome"] for r in noisy if r["method"] == mode))
        for mode in ("fixed", "memory", "refined")
    }
    return dict(
        placement_reference=PLACEMENT,
        pairs=len(grouped),
        step_us=counts,
        interrupted=dict(Counter(r["cause"] for r in interrupted)),
        contact_reference=CONTACT,
        contact_20270116_factor10=contact,
    )


def extract(root):
    source = Sources(root)
    return dict(hand=hand(source), agv=agv(source), ambac=ambac(source), files=source.files)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    print(json.dumps(extract(p.parse_args().root), indent=2, sort_keys=True))
