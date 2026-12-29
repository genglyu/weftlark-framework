"""Portable summaries and local, per-run evidence for the offline rail experiment."""

import csv
import gzip
import io
import json
from collections import defaultdict
from statistics import mean


def save_json(path, value):
    path.write_text(json.dumps(value, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def dump(record, path):
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=2) as out:
        out.write(json.dumps(record, separators=(",", ":"), allow_nan=False))
        out.write("\n")


def load(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def table(rows):
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue()


def summary(r):
    setup = r["setup"]
    result = r["result"]
    fixture, sensors = setup["fixture"], setup["instruments"]
    last = r["path"][-1]
    truth = r["truth"]
    events = r["events"]
    decision = r["decisions"][0] if r["decisions"] else {}
    row = dict(
        run=setup["run"],
        engine=r["engine"],
        case=r["case"],
        seed=r["seed"],
        **fixture,
        **sensors,
        initial=setup["initial"]["name"],
        local_ms=r["activation"]["at_ns"] // 1_000_000 if r["activation"] else None,
        final=r["final_program"],
        outcome=result["outcome"],
        cause=result["cause"],
        phase=result["phase"],
        target=(r["findings"] or {}).get("target"),
        history=(r["findings"] or {}).get("history"),
        constraints=(r["findings"] or {}).get("constraints"),
        requests=r["requests"],
        calls=len(r["decisions"]),
        resumes=len(r["changes"]),
        first_plan=decision.get("reason"),
        first_rmse_um=decision.get("fit_rmse_um"),
        duration_ms=r["duration_ns"] // 1_000_000,
        writes=r["writes"],
        events=len(events),
        rejections=sum(not reply["result"]["ok"] for _, reply in events),
        peak_lag_um=r["peak_lag_um"],
        peak_speed_um_s=r["peak_speed_um_s"],
        end_encoder_um=last["readings"]["encoder"],
        end_station_um=last["readings"]["station"],
        truth_end_um=round(last["load"] * 1e6),
        **{"truth_" + k: int(v) for k, v in truth.items()},
        false_accept=int(result["outcome"] == "success" and not truth["passed"]),
    )
    if r["events"][0][0]["event"]["revision"] == "2":
        row.update(
            initial_rmse_um=decision.get("initial_rmse_um"),
            expanded=decision.get("expanded"),
            estimated_drag=decision.get("estimated_drag"),
        )
    return row


def aggregate(rows):
    groups = defaultdict(list)
    for row in rows:
        if row["seed"] is not None:
            groups[row["engine"], row["case"]].append(row)
    return [
        dict(
            engine=engine,
            case=name,
            n=len(group),
            **{
                key: sum(x["outcome"] == key for x in group)
                for key in ("success", "failure", "unknown")
            },
            closed=sum(x["phase"] == "closed" for x in group),
            truth_passed=sum(x["truth_passed"] for x in group),
            false_accept=sum(x["false_accept"] for x in group),
            requests=sum(x["requests"] for x in group),
            local=sum(x["local_ms"] is not None for x in group),
            calls=sum(x["calls"] for x in group),
            resumes=sum(x["resumes"] for x in group),
            mean_ms=round(mean(x["duration_ms"] for x in group), 2),
            mean_peak_lag_um=round(mean(x["peak_lag_um"] for x in group), 2),
            max_peak_lag_um=max(x["peak_lag_um"] for x in group),
        )
        for (engine, name), group in groups.items()
    ]
