//! A read consumes a bounded observation, never a command. The receiver
//! owns the original sample windows and the evidence for this one request.
use super::{Evidence, Findings, id, optional};
use crate::lock::{digest, fields};
use crate::parse::{grade, positive, time, token};
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::Grade::{self, Fail, Pass, Unknown};

pub(super) fn request(q: &Value) -> bool {
    let actors = ["observer", "consumer", "keeper"];
    fields(
        q,
        &[
            "run",
            "world",
            "id",
            "order",
            "tray",
            "observer",
            "consumer",
            "keeper",
            "predicate",
            "read_pin",
            "route",
            "channel",
            "clock",
            "clock_epoch",
            "mapping",
            "asked_ns",
            "accepted_ns",
            "ready_by_ns",
            "decision_ns",
            "until_ns",
            "ttl_ns",
        ],
    ) && matches!(q["world"].as_str(), Some("simulation" | "physical"))
        && q["predicate"] == "tray_identity"
        && ["run", "id", "order", "tray", "channel", "clock"]
            .iter()
            .all(|k| token(&q[*k]))
        && actors.iter().all(|k| token(&q[*k]))
        && actors
            .iter()
            .map(|k| q[*k].as_str())
            .collect::<BTreeSet<_>>()
            .len()
            == actors.len()
        && positive(&q["clock_epoch"])
        && ["read_pin", "route", "mapping"]
            .iter()
            .all(|k| digest(&q[*k]))
        && q["read_pin"] != q["route"]
        && time(&q["ttl_ns"]).is_some_and(|v| v > 0)
        && window(q).unwrap_or(false)
}

fn window(q: &Value) -> Option<bool> {
    let accepted = time(&q["accepted_ns"])?;
    let ready_by = time(&q["ready_by_ns"])?;
    Some(
        time(&q["asked_ns"])? <= accepted
            && accepted <= ready_by
            && ready_by <= time(&q["decision_ns"])?
            && accepted < time(&q["until_ns"])?,
    )
}

struct Source {
    lower: u64,
    upper: u64,
    processed: u64,
}

impl Source {
    fn decode(v: &Value) -> Option<Self> {
        if !fields(v, &["raw", "lower_ns", "upper_ns", "processed_ns"]) || !digest(&v["raw"]) {
            return None;
        }
        Some(Self {
            lower: time(&v["lower_ns"])?,
            upper: time(&v["upper_ns"])?,
            processed: time(&v["processed_ns"])?,
        })
    }
    fn available(&self, accepted: u64) -> bool {
        accepted <= self.lower && self.lower <= self.upper && self.upper <= self.processed
    }
}

pub(super) fn check(
    q: &Value,
    r: &Value,
    ids: &mut Evidence,
    notes: &mut Findings,
) -> Option<Grade> {
    if r.is_null() {
        return Some(notes.mark(Unknown, "no_read"));
    }
    if !fields(
        r,
        &[
            "request",
            "pin",
            "mapping",
            "remote",
            "local",
            "sent_ns",
            "arrived_ns",
            "registered_ns",
            "ready_ns",
            "check_ns",
            "bound_ns",
            "checked_ns",
            "used_ns",
            "seen",
            "live",
            "proof",
        ],
    ) || !digest(&r["request"])
        || !digest(&r["pin"])
        || !optional(&r["mapping"], digest)
        || !optional(&r["proof"], digest)
        || !optional(&r["used_ns"], |v| time(v).is_some())
        || !optional(&r["bound_ns"], |v| time(v).is_some())
    {
        return None;
    }
    let accepted = time(&q["accepted_ns"])?;
    let decision = time(&q["decision_ns"])?;
    let remote = Source::decode(&r["remote"])?;
    let local = Source::decode(&r["local"])?;
    let sent = time(&r["sent_ns"])?;
    let arrived = time(&r["arrived_ns"])?;
    let registered = time(&r["registered_ns"])?;
    let ready = time(&r["ready_ns"])?;
    let check = time(&r["check_ns"])?;
    let checked = time(&r["checked_ns"])?;
    let evidence = [grade(&r["seen"])?, grade(&r["live"])?];
    for source in [&r["remote"], &r["local"]] {
        ids.insert(id(source));
        ids.insert(source["raw"].as_str()?.to_owned());
    }
    let duplicate = r["proof"]
        .as_str()
        .is_some_and(|p| !ids.insert(p.to_owned()));
    ids.insert(id(r));
    let verdict = if r["request"] != id(q) || r["pin"] != q["read_pin"] {
        notes.mark(Fail, "read_binding")
    } else if r["remote"]["raw"] == r["local"]["raw"] || duplicate {
        notes.mark(Fail, "read_reuse")
    } else if r["mapping"] != q["mapping"] {
        notes.mark(Unknown, "read_clock")
    } else if checked > decision {
        // No verdict from a check that was still running at the decision.
        notes.mark(Unknown, "not_ready")
    } else if !remote.available(accepted)
        || !local.available(accepted)
        || remote.processed > sent
        || sent > arrived
        || arrived.max(local.processed) > registered
        || registered > ready
        || ready > check
        || check > checked
    {
        notes.mark(Unknown, "read_order")
    } else if ready > time(&q["ready_by_ns"])? {
        notes.mark(Unknown, "late_bundle")
    } else if evidence.contains(&Fail) {
        notes.mark(Fail, "read_veto")
    } else if evidence.contains(&Unknown) {
        notes.mark(Unknown, "read_unproved")
    } else if let Some(bound) = time(&r["bound_ns"]) {
        // Every ns value is <= i64::MAX. Pairwise sums fit u64.
        let deadline =
            time(&q["until_ns"])?.min(remote.lower.min(local.lower) + time(&q["ttl_ns"])?);
        let last = check + bound;
        if last >= deadline || last > decision || checked > last {
            notes.mark(Unknown, "read_deadline")
        } else if !time(&r["used_ns"]).is_some_and(|t| (checked..=last).contains(&t))
            || r["proof"].is_null()
        {
            notes.mark(Unknown, "read_unconfirmed")
        } else {
            Pass
        }
    } else {
        notes.mark(Unknown, "read_unbounded")
    };
    Some(verdict)
}
