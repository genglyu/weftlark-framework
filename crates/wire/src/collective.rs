//! Collective 1 checks a Learning 1 promotion for one recipient. Donor choices,
//! current membership, calibration, artifact bytes and score provenance come
//! from trusted records outside this offline comparison. No control is granted.
use crate::learning;
use crate::lock::{digest, fields, hex, manifest_id};
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::{Digest, Id};

pub mod achievement;
pub mod branches;
pub mod coverage;
pub mod exchange;
pub mod sharing;

pub const VERSION: &str = "1";
const INVALID: &str = "invalid_collective";
type Check = Result<(), &'static str>;

fn id(value: &Value) -> String {
    hex(&manifest_id(value))
}
fn token(value: &Value) -> bool {
    value.as_str().is_some_and(Id::is_token)
}
fn all<'a>(v: &'a Value, valid: impl FnMut(&'a Value) -> bool) -> bool {
    v.as_array().is_some_and(|xs| xs.iter().all(valid))
}
fn refs(v: &Value, keys: &[&str]) -> bool {
    keys.iter().all(|k| digest(&v[*k]))
}
fn table(v: &Value) -> bool {
    v.as_object()
        .is_some_and(|map| map.iter().all(|(k, x)| Id::is_token(k) && digest(x)))
}
fn unit(v: &Value) -> bool {
    fields(v, &["collective", "context", "portable", "local"])
        && v["collective"] == VERSION
        && refs(v, &["context", "local"])
        && table(&v["portable"])
}
fn context(v: &Value) -> bool {
    fields(
        v,
        &[
            "subject",
            "world",
            "domain",
            "interface",
            "structure",
            "adapter",
            "calibration",
            "members",
        ],
    ) && token(&v["subject"])
        && matches!(v["world"].as_str(), Some("simulation" | "physical"))
        && refs(
            v,
            &["domain", "interface", "structure", "adapter", "calibration"],
        )
        && all(&v["members"], |m| {
            fields(m, &["role", "selection", "context"])
                && token(&m["role"])
                && learning::selection(&m["selection"])
                && digest(&m["context"])
        })
}
fn method(v: &Value) -> bool {
    fields(
        v,
        &[
            "collective",
            "kind",
            "algorithm",
            "sources",
            "ancestor",
            "resolve",
        ],
    ) && v["collective"] == VERSION
        && matches!(v["kind"].as_str(), Some("local" | "transfer" | "merge"))
        && digest(&v["algorithm"])
        && table(&v["resolve"])
        && (v["ancestor"].is_null()
            || (fields(&v["ancestor"], &["selection", "portable"])
                && (v["ancestor"]["selection"].is_null() || digest(&v["ancestor"]["selection"]))
                && table(&v["ancestor"]["portable"])))
        && all(&v["sources"], |s| {
            fields(s, &["origin", "relation", "mapping"])
                && refs(s, &["origin", "mapping"])
                && matches!(s["relation"].as_str(), Some("same" | "mirror" | "adapt"))
        })
}
fn origin(o: &Value) -> bool {
    fields(o, &["selection", "release", "context", "unit"])
        && learning::selection(&o["selection"])
        && learning::release(&o["release"])
        && context(&o["context"])
        && unit(&o["unit"])
}

fn shape(v: &Value) -> bool {
    fields(
        v,
        &[
            "collective",
            "decision",
            "context",
            "base_unit",
            "unit",
            "method",
            "origins",
            "evidence",
        ],
    ) && v["collective"] == VERSION
        && v["decision"]["selection"]["action"] == "promote"
        && context(&v["context"])
        && unit(&v["base_unit"])
        && unit(&v["unit"])
        && method(&v["method"])
        && all(&v["origins"], origin)
        && all(&v["evidence"], |e| {
            fields(
                e,
                &["run", "group", "context", "release_id", "trace", "joint"],
            ) && token(&e["run"])
                && refs(e, &["group", "context", "release_id", "trace"])
                && (e["joint"].is_null() || digest(&e["joint"]))
        })
}

// A group's materialized snapshot names one accepted choice per required role.
// Sorting by role makes the identity independent of discovery order.
fn valid_members(ctx: &Value) -> bool {
    let mut subjects = BTreeSet::from([ctx["subject"].as_str()]);
    let mut previous = None;
    all(&ctx["members"], |m| {
        let choice = &m["selection"];
        let role = m["role"].as_str();
        let ordered = previous < role;
        previous = role;
        ordered && choice["world"] == ctx["world"] && subjects.insert(choice["subject"].as_str())
    })
}

fn valid_context(ctx: &Value, selection: &Value) -> bool {
    ["subject", "domain", "world"]
        .iter()
        .all(|k| ctx[*k] == selection[*k])
        && valid_members(ctx)
}

// Local loading and cross-subject sharing use the same content chain.
fn linked_unit(o: &Value, part: &str) -> bool {
    let choice = &o["selection"];
    let source = &o["context"];
    valid_context(source, choice)
        && o["unit"]["context"] == id(source)
        && choice["release_id"] == id(&o["release"])
        && o["release"]["artifacts"][part] == id(&o["unit"])
}

fn linked_origin(o: &Value, target: &Value, part: &str) -> bool {
    let choice = &o["selection"];
    choice["world"] == target["world"]
        && (choice["subject"] != target["subject"] || choice["domain"] != target["domain"])
        && linked_unit(o, part)
}

fn check_sources(v: &Value, part: &str) -> Check {
    let ctx = &v["context"];
    let origins = v["origins"].as_array().ok_or(INVALID)?;
    let sources = v["method"]["sources"].as_array().ok_or(INVALID)?;
    if origins.len() != sources.len() {
        return Err("wrong_origin");
    }
    let mut selected = BTreeSet::new();
    for (o, s) in origins.iter().zip(sources) {
        let choice = &o["selection"];
        let source = &o["context"];
        if s["origin"] != id(o) || !selected.insert(id(choice)) || !linked_origin(o, ctx, part) {
            return Err("wrong_origin");
        }
        if ctx["interface"] != source["interface"]
            || (s["relation"] == "same" && ctx["structure"] != source["structure"])
        {
            return Err("incompatible_interface");
        }
    }
    Ok(())
}

// Absence is a value, so deletion can agree or conflict with another change.
// A conflict must name a branch that actually changed this entry.
fn merge(v: &Value) -> Check {
    let m = &v["method"];
    let at = &m["ancestor"]["selection"];
    let ancestor = m["ancestor"]["portable"]
        .as_object()
        .ok_or("wrong_method")?;
    let resolve = m["resolve"].as_object().ok_or(INVALID)?;
    let actual = v["unit"]["portable"].as_object().ok_or(INVALID)?;
    let mut branches = vec![(
        v["decision"]["selection"]["previous"]
            .as_str()
            .ok_or(INVALID)?
            .to_owned(),
        v["base_unit"]["portable"].as_object().ok_or(INVALID)?,
    )];
    for o in v["origins"].as_array().ok_or(INVALID)? {
        branches.push((
            id(&o["selection"]),
            o["unit"]["portable"].as_object().ok_or(INVALID)?,
        ));
    }
    if (at.is_null() && !ancestor.is_empty())
        || branches
            .iter()
            .any(|(key, table)| at == key && *table != ancestor)
    {
        return Err("wrong_method");
    }
    let keys: BTreeSet<_> = ancestor
        .keys()
        .chain(actual.keys())
        .chain(branches.iter().flat_map(|(_, table)| table.keys()))
        .collect();
    let mut conflicts = 0;
    let mut wrong = false;
    for k in keys {
        let prior = ancestor.get(k);
        let mut edits = branches
            .iter()
            .map(|(_, t)| t.get(k))
            .filter(|&value| value != prior);
        let first = edits.next().unwrap_or(prior);
        let expected = if edits.any(|value| value != first) {
            conflicts += 1;
            let pick = resolve
                .get(k)
                .and_then(Value::as_str)
                .ok_or("unresolved_conflict")?;
            let (_, table) = branches
                .iter()
                .find(|(key, table)| key == pick && table.get(k) != prior)
                .ok_or("unresolved_conflict")?;
            table.get(k)
        } else {
            first
        };
        wrong |= actual.get(k) != expected;
    }
    if wrong || resolve.len() != conflicts {
        return Err("wrong_merge");
    }
    Ok(())
}

fn retains_base(base: &Value, shared: &Value) -> bool {
    base.as_object()
        .is_some_and(|slots| slots.iter().all(|(k, value)| &shared[k] == value))
}

fn check_method(v: &Value, part: &str) -> Check {
    let d = &v["decision"];
    let m = &v["method"];
    let origins = v["origins"].as_array().ok_or(INVALID)?;
    if d["change"]["method"] != id(m)
        || d["base"]["artifacts"][part] != id(&v["base_unit"])
        || d["candidate"]["artifacts"][part] != id(&v["unit"])
    {
        return Err("wrong_method");
    }
    if m["kind"] == "merge" {
        if origins.is_empty() {
            return Err("wrong_method");
        }
        return merge(v);
    }
    if !m["ancestor"].is_null() || m["resolve"] != serde_json::json!({}) {
        return Err("wrong_method");
    }
    match (m["kind"].as_str(), origins.as_slice()) {
        (Some("local"), []) => Ok(()),
        (Some("transfer"), [one]) => {
            let shared = &one["unit"]["portable"];
            if !retains_base(&v["base_unit"]["portable"], shared) {
                return Err("merge_required");
            }
            if shared != &v["unit"]["portable"] {
                return Err("wrong_merge");
            }
            Ok(())
        }
        _ => Err("wrong_method"),
    }
}

fn check_evidence(v: &Value, context_id: &str) -> Check {
    let d = &v["decision"];
    let old = &d["candidate"]["parent"];
    let new = &d["selection"]["release_id"];
    let group = !v["context"]["members"]
        .as_array()
        .ok_or(INVALID)?
        .is_empty();
    let practice = d["change"]["practice"].as_array().ok_or(INVALID)?;
    let trials = d["review"]["trials"].as_array().ok_or(INVALID)?;
    let mut receipts = v["evidence"].as_array().ok_or(INVALID)?.iter();
    let mut raw = BTreeSet::new();
    let learning = practice.iter().map(|p| (p, &p["group"], old));
    let paired = trials.iter().flat_map(|t| {
        [
            (&t["before"], &t["group"], old),
            (&t["after"], &t["group"], new),
        ]
    });
    for (obs, condition, release) in learning.chain(paired) {
        let e = receipts.next().ok_or("wrong_evidence")?;
        if e["context"] != context_id
            || &e["release_id"] != release
            || e["run"] != obs["run"]
            || &e["group"] != condition
            || obs["evidence"] != id(e)
            || !raw.insert(e["trace"].as_str())
        {
            return Err("wrong_evidence");
        }
        if group && e["joint"].is_null() {
            return Err("missing_joint");
        }
        if !e["joint"].is_null() && (!group || !raw.insert(e["joint"].as_str())) {
            return Err("wrong_evidence");
        }
    }
    if receipts.next().is_some() {
        return Err("wrong_evidence");
    }
    Ok(())
}

/// Check an offline candidate against trusted snapshots. The caller must pin
/// sources, re-read the recipient and perform a conditional append separately.
pub fn check(v: &Value) -> Result<Digest, &'static str> {
    if !shape(v) {
        return Err(INVALID);
    }
    let d = &v["decision"];
    let accepted = learning::check(d)?;
    let part = d["change"]["part"].as_str().ok_or(INVALID)?;
    let ctx = &v["context"];
    let context_id = id(ctx);
    if !valid_context(ctx, &d["selection"])
        || v["base_unit"]["context"] != context_id
        || v["unit"]["context"] != context_id
    {
        return Err("wrong_context");
    }
    check_sources(v, part)?;
    check_method(v, part)?;
    check_evidence(v, &context_id)?;
    Ok(accepted)
}
