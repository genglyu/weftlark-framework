//! Checked JSON Lines adapter for Recovery 1. No scheduling or device writes.
use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, grade_name, parse, positive, time};
use crate::usage::hash;
use serde_json::{Value, json};
use std::collections::BTreeSet;
use weftlark::Digest;
use weftlark::recovery::{
    Assessment, Binding, Decision, Event, Origin, Plan, Report, Selection, Task,
};

fn count(v: &Value) -> Option<u32> {
    positive(v).then_some(())?;
    u32::try_from(v.as_u64()?).ok()
}

fn binding(v: &Value) -> Option<Binding> {
    Some(Binding {
        task: hash(&v["task"])?,
        run: hash(&v["run"])?,
        attempt: count(&v["attempt"])?,
    })
}

fn optional_digest(v: &Value) -> Option<Option<Digest>> {
    if v.is_null() {
        Some(None)
    } else {
        Some(Some(hash(v)?))
    }
}

fn assessment(v: &Value) -> Option<Assessment> {
    fields(
        v,
        &[
            "op",
            "at_ns",
            "task",
            "run",
            "attempt",
            "sample_ns",
            "proof",
            "actual",
            "effect",
            "goal",
            "history",
            "exit",
        ],
    )
    .then_some(())?;
    Some(Assessment {
        binding: binding(v)?,
        sample_ns: time(&v["sample_ns"])?,
        proof: hash(&v["proof"])?,
        actual: grade(&v["actual"])?,
        effect: grade(&v["effect"])?,
        goal: grade(&v["goal"])?,
        history: grade(&v["history"])?,
        exit: grade(&v["exit"])?,
    })
}

fn selection(v: &Value) -> Option<Selection> {
    fields(
        v,
        &[
            "op",
            "at_ns",
            "plan",
            "current",
            "identity",
            "entry",
            "coverage",
            "authority",
        ],
    )
    .then_some(())?;
    let p = &v["plan"];
    fields(
        p,
        &[
            "task",
            "run",
            "attempt",
            "after",
            "origin",
            "method",
            "route",
            "hypotheses",
            "snapshot",
            "sample_ns",
            "until_ns",
            "need_ns",
        ],
    )
    .then_some(())?;
    Some(Selection {
        plan: Plan {
            binding: binding(p)?,
            after: hash(&p["after"])?,
            origin: match p["origin"].as_str()? {
                "planned" => Origin::Planned,
                "procedure" => Origin::Procedure,
                _ => return None,
            },
            method: hash(&p["method"])?,
            route: hash(&p["route"])?,
            hypotheses: optional_digest(&p["hypotheses"])?,
            snapshot: hash(&p["snapshot"])?,
            sample_ns: time(&p["sample_ns"])?,
            until_ns: time(&p["until_ns"])?,
            need_ns: time(&p["need_ns"])?,
        },
        id: manifest_id(p),
        current: optional_digest(&v["current"])?,
        identity: grade(&v["identity"])?,
        entry: grade(&v["entry"])?,
        coverage: grade(&v["coverage"])?,
        authority: grade(&v["authority"])?,
    })
}

/// Check a complete history. The caller must authenticate scoped originals
/// and prevent truncation or replay of an already selected branch.
pub fn review(packet: &Value) -> Option<Report> {
    fields(packet, &["contract", "events"]).then_some(())?;
    let c = &packet["contract"];
    if !fields(
        c,
        &["recovery", "mission", "start_ns", "deadline_ns", "limit"],
    ) || c["recovery"] != "1"
        || !digest(&c["mission"])
    {
        return None;
    }
    let start = time(&c["start_ns"])?;
    let mut task = Task::new(
        manifest_id(c),
        start,
        time(&c["deadline_ns"])?,
        count(&c["limit"])?,
    )
    .ok()?;
    let mut report = task.status(start).ok()?;
    let mut seen = BTreeSet::new();
    for v in packet["events"].as_array()? {
        let at = time(v.get("at_ns")?)?;
        let a;
        let s;
        let event = match v.get("op")?.as_str()? {
            "assess" => {
                a = assessment(v)?;
                Event::Assess(&a)
            }
            "select" => {
                s = selection(v)?;
                Event::Select(&s)
            }
            "violation" if fields(v, &["op", "task", "attempt", "at_ns", "proof"]) => {
                Event::Violation {
                    task: hash(&v["task"])?,
                    attempt: count(&v["attempt"])?,
                    proof: hash(&v["proof"])?,
                }
            }
            _ => return None,
        };
        report = task.apply(at, event, |id| seen.insert(id)).ok()?;
    }
    Some(report)
}

/// Encode a checked report. This does not consume a second selection.
pub fn answer(report: Report) -> Value {
    use Decision::*;
    let (next, reason) = match report.decision {
        Initial => ("wait", "initial"),
        Violation => ("stop", "violation"),
        Verified => ("done", "verified"),
        Deadline => ("stop", "deadline"),
        History => ("observe", "history"),
        Goal => ("observe", "goal"),
        Execution => ("observe", "execution"),
        Effect => ("observe", "effect"),
        Outstanding => ("hold", "outstanding"),
        Budget => ("stop", "budget"),
        Unmet => ("plan", "unmet"),
        Stale => ("discard", "stale"),
        Snapshot => ("observe", "snapshot"),
        Authority => ("hold", "authority"),
        Identity => ("observe", "identity"),
        Entry => ("observe", "entry"),
        Alternatives => ("review", "alternatives"),
        Reserve => ("stop", "reserve"),
        Selected => ("prepare", "selected"),
    };
    json!({"next":next,"reason":reason,"attempt":report.binding.attempt,"run":hex(&report.binding.run),
        "goal":grade_name(report.goal),"exit":grade_name(report.exit)})
}

pub fn reply(line: &mut [u8]) -> Value {
    parse(line).as_ref().and_then(review).map(answer).unwrap_or_else(||
        json!({"next":"invalid","reason":"invalid_recovery","attempt":null,"run":null,"goal":null,"exit":null}))
}
