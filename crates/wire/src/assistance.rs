//! Offline composition example: borrow an observation, separately check
//! object custody, inspect a different action, and account for the route.
//! No function in this module grants authority or dispatches a command.
mod acquisitions;
mod execution;
mod read;

use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, parse, time, token};
use crate::{membership, usage};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use weftlark::Digest;
use weftlark::Grade::{self, Fail, Pass, Unknown};
use weftlark::usage::{Continuity, Coverage};

type Evidence = BTreeSet<String>;

fn id(v: &Value) -> String {
    hex(&manifest_id(v))
}

fn optional(v: &Value, valid: fn(&Value) -> bool) -> bool {
    v.is_null() || valid(v)
}

fn label(g: Grade) -> &'static str {
    match g {
        Pass => "pass",
        Fail => "fail",
        Unknown => "unknown",
    }
}

#[derive(Default)]
struct Findings(BTreeSet<&'static str>);
impl Findings {
    fn mark(&mut self, verdict: Grade, reason: &'static str) -> Grade {
        self.0.insert(reason);
        verdict
    }
}

// This independent monitor covers the same tray from the effective read to
// the last check. Use 2 must protect the *next* interval, through actual use.
fn custody(
    p: &Value,
    conclusion: Option<&str>,
    end: u64,
    ids: &mut Evidence,
    notes: &mut Findings,
) -> Option<Grade> {
    let c = &p["custody"];
    if c.is_null() {
        return Some(notes.mark(Unknown, "no_custody"));
    }
    if !fields(c, &["conclusion", "keeper", "through_ns", "segments"])
        || !token(&c["keeper"])
        || !digest(&c["conclusion"])
    {
        return None;
    }
    let through = time(&c["through_ns"])?;
    let start = time(&p["read"]["used_ns"]);
    let seal = usage::hash(&c["conclusion"])?;
    ids.insert(c["conclusion"].as_str()?.to_owned());
    let mut history = start.and_then(|t| Continuity::new(seal, t));
    let mut covered = None;
    let mut previous = None;
    let mut uncertain = false;
    let mut lost = false;
    let segments = c["segments"].as_array()?;
    for segment in segments {
        if !fields(segment, &["from_ns", "through_ns", "state", "proof"])
            || !optional(&segment["proof"], digest)
        {
            return None;
        }
        let from = time(&segment["from_ns"])?;
        let to = time(&segment["through_ns"])?;
        let state = grade(&segment["state"])?;
        ids.insert(id(segment));
        uncertain |= segment["proof"].is_null();
        // Keep explicit losses even if an earlier gap already latched.
        lost |= state == Fail;
        uncertain |= previous.is_some_and(|prev| from < prev);
        previous = Some(from);
        let span = Coverage {
            seal,
            from_ns: from,
            through_ns: to,
            intact: state,
        };
        if let Some(h) = &mut history {
            uncertain |= h.check(to, Some(span)) != Pass;
        }
        covered = Some(to);
    }
    ids.insert(id(c));
    // A segment cannot cite a later record either. Index every claim
    // before checking proof IDs, and retain all IDs even after a veto.
    let mut reused = false;
    for proof in segments.iter().filter_map(|s| s["proof"].as_str()) {
        reused |= !ids.insert(proof.to_owned());
    }
    Some(if conclusion.is_none() {
        notes.mark(Unknown, "no_conclusion")
    } else if c["conclusion"].as_str() != conclusion || c["keeper"] != p["request"]["keeper"] {
        notes.mark(Fail, "custody_binding")
    } else if lost || reused {
        notes.mark(
            Fail,
            if lost {
                "custody_lost"
            } else {
                "custody_reuse"
            },
        )
    } else if uncertain || covered != Some(through) || through != end {
        notes.mark(Unknown, "custody_gap")
    } else {
        Pass
    })
}

// Use the real Membership state machine. Empty held resources alone could
// also mean the attempt never bound anything. Match the original release.
fn channel(p: &Value, mut ids: Evidence) -> Option<&'static str> {
    let log = &p["channel"];
    if log.is_null() {
        return Some("unknown");
    }
    let reviewed = membership::review(log)?;
    let q = &p["request"];
    if ["world", "run", "clock", "clock_epoch"]
        .iter()
        .any(|k| log["scope"][*k] != q[*k])
    {
        return Some("unknown");
    }
    let mut bound = false;
    for (event, result) in log["events"]
        .as_array()?
        .iter()
        .zip(reviewed["results"].as_array()?)
    {
        if result["code"] != "ok" {
            continue;
        }
        if event["op"] == "bind" {
            let selection = &event["selection"];
            if selection["job"] == q["id"]
                && id(selection) == q["route"]
                && selection["members"].get(q["observer"].as_str()?).is_some()
                && selection["claims"].as_array()?.contains(&q["channel"])
            {
                bound = true;
                // A chosen route and its member descriptions identify
                // obligations. None of them prove a subsequent exit.
                ids.insert(selection["scope"].as_str()?.to_owned());
                ids.insert(selection["plan"].as_str()?.to_owned());
                ids.insert(id(event));
                for member in selection["members"].as_object()?.values() {
                    ids.insert(id(member));
                    ids.insert(member["manifest"].as_str()?.to_owned());
                }
            }
        } else if bound
            && event["op"] == "release"
            && event["job"] == q["id"]
            && event["pin"] == q["route"]
        {
            for value in event["members"]
                .as_object()?
                .values()
                .chain(event["claims"].as_object()?.values())
            {
                let proof = value.as_str()?;
                if !ids.insert(proof.to_owned()) {
                    return Some("held");
                }
            }
            return Some("released");
        }
    }
    Some(if bound { "held" } else { "unknown" })
}

/// Inspect a complete archive with locally frozen identities. This is a
/// retrospective review. An independent action's own Use 2 result is
/// retained even when the extra cross-stage check vetoes that action.
/// Use only if raw and control evidence IDs already identify canonical
/// acquisitions. For wrappers and aggregates use [`review_with_origins`].
pub fn review(data: &Value) -> Option<Value> {
    review_with_origins(data, |key| Some(BTreeSet::from([*key])))
}

/// Resolve read and control evidence to the original acquisition IDs
/// using a frozen, independently verified local index. A missing or empty
/// entry cannot establish freshness. An intersection vetoes reuse even
/// when a wrapper changes the ID. The resolver must expand all parents
/// and return `None` on incomplete provenance. It cannot grant authority.
pub fn review_with_origins(
    data: &Value,
    origins: impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
) -> Option<Value> {
    if !fields(
        data,
        &["request", "read", "custody", "action", "channel", "outcome"],
    ) || !read::request(&data["request"])
    {
        return None;
    }
    let q = &data["request"];
    let mut notes = Findings::default();
    let mut ids = Evidence::from([id(q)]);
    for field in ["read_pin", "route", "mapping"] {
        ids.insert(q[field].as_str()?.to_owned());
    }
    let mut read = read::check(q, &data["read"], &mut ids, &mut notes)?;
    let action = &data["action"];
    let (checked, end) = if action.is_null() {
        (Value::Null, time(&q["decision_ns"])?)
    } else {
        (usage::review_v2(action)?, time(&action["first"]["at_ns"])?)
    };
    let captures = acquisitions::Acquisitions::collect(data, origins)?;
    if data["read"]["proof"]
        .as_str()
        .is_some_and(|proof| captures.read.ids.contains(proof))
    {
        read = notes.mark(Fail, "read_reuse");
    }
    ids.extend(captures.read.ids.iter().cloned());
    let conclusion = (read == Pass).then(|| id(&data["read"]));
    let custody = custody(data, conclusion.as_deref(), end, &mut ids, &mut notes)?;
    if !action.is_null() {
        execution::retain_intent(&action["intent"], &mut ids)?;
    }
    let admission =
        execution::admission(data, &checked, read, custody, &ids, &captures, &mut notes)?;
    let outcome = execution::outcome(data, &checked, admission, captures, &mut ids, &mut notes)?;
    let channel = channel(data, ids)?;
    Some(json!({
        "error":null,"read":label(read),"conclusion":conclusion,
        "custody":label(custody),"admission":label(admission),"action":checked,
        "outcome":label(outcome),"channel":channel,"reasons":notes.0
    }))
}

/// Strict one-line offline review. Missing evidence is different from a
/// malformed record. Preserve the original archive in either case.
pub fn reply(bytes: &mut [u8]) -> Value {
    parse(bytes)
        .and_then(|p| review(&p))
        .unwrap_or_else(|| json!({"error":"invalid_assistance"}))
}
