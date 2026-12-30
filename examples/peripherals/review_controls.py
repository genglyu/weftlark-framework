"""Expected outcomes for the negative controls, independent of device probes."""

from weftlark.lock import require

REJECT = {
    "missing": [
        "empty",
        "trigger_only",
        "array_only",
        "depth_only",
        "unsupported",
        "bad_firmware",
        "missing_lane",
        "sensor_delay",
        "aliased_serial",
    ],
    "missing unchecked": ["backwards", "misaligned"],
    "unchecked": ["bad_depth", "inconsistent_clock", "wrong_material"],
    "missing period": ["slow"],
    "busy": ["busy"],
    "unselected": ["unselected"],
    "expired": ["horizon"],
    "ambiguous": ["tie", "tie_depth"],
    "budget_exhausted": ["budget"],
}
PASS = {
    "just_enough": 11,
    "converted_only": 71,
    "fastest": 11,
    "unknown_extra": 11,
    "reordered": 11,
    "failed_fast_path": 71,
}


def admission(review, cases):
    expected = {name: cause for cause, keys in REJECT.items() for name in keys}
    require(set(cases) == expected.keys() | PASS.keys(), "admission_cases")
    for name, case in cases.items():
        result = case["result"]
        review.resolve(case["snapshot"], result)
        require(case["writes"] == 0 and case["refusal"] == result["error"], "unbound_write")
        if name in PASS:
            require(
                result["error"] is None
                and result["plan"]["steps"][-1]["provider"] == f"bus.{PASS[name]}",
                "wrong_choice",
            )
        else:
            why = expected[name]
            if why in ("ambiguous", "budget_exhausted"):
                require(result["error"] == why, "wrong_error")
            else:
                require(
                    result["error"] == "unavailable" and result["reasons"] == why.split(),
                    "wrong_reason",
                )


def sequence(review, phases):
    expected = [
        ([], None),
        ([11], None),
        ([11, 39], 11),
        ([11, 39, 71], 11),
        ([39, 71], 71),
        ([71], None),
        ([39, 71], 71),
    ]
    for i, (record, (active, picked)) in enumerate(zip(phases, expected, strict=True), start=1):
        result = record["result"]
        d = review.resolve(record["snapshot"], result)
        require(
            record["writes"] == 0 and record["active"] == active and d["scope"]["epoch"] == i,
            "registration",
        )
        visible = sorted(int(k[4:]) for k in d["offers"] if k.startswith("bus."))
        require(visible == active, "stale_inventory")
        if picked is None:
            require(
                result["error"] == record["refusal"] == "unavailable", "incomplete_inventory"
            )
        else:
            require(
                record["refusal"] is None
                and result["plan"]["steps"][-1]["provider"] == f"bus.{picked}",
                "wrong_hot_route",
            )


def losses(review, rows):
    cases = {("after_receipt", i, "gate") for i in range(1, 5)}
    cases.update(("before_write", i, "gate") for i in range(1, 6))
    cases.update(
        ("after_receipt", 2, k) for k in ("witness", "epoch", "selection", "reservation")
    )
    cases.update(
        [("after_proposal", 3, "precommit"), ("tick", 100, "expiry"), ("tick", 176, "expiry")]
    )
    for row in rows:
        phase, seq, fault = row["phase"], row["seq"], row["fault"]
        cases.remove((phase, seq, fault))
        binding = review.binding(row["pin"])
        review.wiring(binding, row, False)
        events, writes = row["events"], row["writes"]
        reason = {"epoch": "dependency_replaced", "expiry": "dependency_expired"}.get(
            fault, "dependency_missing"
        )
        at = seq * 1000000 if phase == "tick" else 172000000 + (seq - 1) * 2000000
        uncertain = phase == "before_write"
        done = (
            (2 if seq == 176 else 0) if phase == "tick" else seq - int(phase != "after_receipt")
        )
        require(
            row["cause"] == reason and row["status"] == ["retiring", "vetoed", "unknown"],
            "loss_not_retired",
        )
        require(
            row["uncertain"] is uncertain
            and row["old_ports"] == "binding_inactive"
            and row["retry"] == "retired_run",
            "revival_or_false_receipt",
        )
        require(
            row["dispatched"] == done + int(uncertain)
            and row["receipts"] == len(writes) == done,
            "write_after_loss",
        )
        require(
            events[-1]
            == dict(op="veto", now=at, reason=reason, uncertain=uncertain, pin=row["pin"]),
            "veto_time",
        )
        require(
            all(
                e["pin"] == row["pin"]
                and e["op"] in ("observe", "propose", "commit", "ack")
                and e["now"] <= at
                for e in events[:-1]
            ),
            "unproven_exit",
        )
        for op, count in (
            ("commit", row["dispatched"]),
            ("ack", done),
            ("propose", row["dispatched"] + int(phase == "after_proposal")),
        ):
            require(
                [e["seq"] for e in events if e["op"] == op] == list(range(1, count + 1)), op
            )
        commands = [[e["now"], e["seq"], e["values"]] for e in events if e["op"] == "commit"]
        require(commands[:done] == writes, "changed_commands")
        if fault in ("gate", "witness"):
            require(row["losses"] == [[at, 11 if fault == "gate" else 39]], "wrong_disconnect")
        advice = row["advice"]
        review.resolve(row["remaining"], advice)
        if fault == "gate":
            require(advice["plan"]["steps"][-1]["provider"] == "bus.71", "lost_alternative")
        elif fault != "epoch":
            require(advice["error"] == "unavailable", "stale_advice")
    require(not cases, "missing_loss")


def controls(review, data):
    admission(review, data["admission"])
    sequence(review, data["registration"])
    losses(review, data["drops"])
    restored = data["recovery"]
    cold = review.episode(restored, "converted")
    docked = data["docked"]
    require(
        docked["rechecked"] == data["registration"][-1]["snapshot"]
        and review.episode(docked, "converted") == cold,
        "in_place_docking",
    )
    snapshot = review.obj(restored["rechecked"])
    require(
        snapshot["scope"]["epoch"] == 2
        and restored["row"]["grade"] == "success"
        and restored["row"]["truth"],
        "no_requalification",
    )
    masks = data["masks"]
    outcomes = {
        "switch": ("direct", "unknown", False, ["no_edge"], 0),
        "centre": ("converted", "unknown", False, ["no_edge"], 0),
        "unused": ("both", "success", True, [], 5),
        "witness": ("converted", "failure", True, ["miss"], 5),
    }
    require(set(masks) == set(outcomes), "mask_coverage")
    for key, entry in masks.items():
        route, grade, truth, requests, count = outcomes[key]
        review.episode(entry, route)
        row = entry["row"]
        require(
            row["grade"] == grade
            and row["truth"] == truth
            and row["requests"] == requests
            and row["dispatches"] == count
            and entry["changed"] > 0,
            "causal_check",
        )
        reads = review.obj(entry["telemetry"])["reads"]
        covered = {a for _, _, addresses, _, _ in reads for a in addresses}
        overlap = covered.intersection(entry["addresses"])
        require(bool(overlap) == (key != "unused"), "wrong_mask")
