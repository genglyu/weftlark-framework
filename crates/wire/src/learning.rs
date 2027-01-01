//! Offline Learning 1 decision checks. Stored history, released components,
//! actual trial measurements and review authorship must be trusted separately.
use crate::lock::{BEHAVIOR, digest, fields, hex, inventory, manifest_id};
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::{Digest, Id, LOCK_VERSION, PROTOCOL_VERSION, SCOPE_VERSION};

pub const VERSION: &str = "1";
const INVALID: &str = "invalid_learning";

fn token(v: &Value) -> bool {
    v.as_str().is_some_and(Id::is_token)
}

fn id(v: &Value) -> String {
    hex(&manifest_id(v))
}

fn list(v: &Value, valid: impl Fn(&Value) -> bool) -> bool {
    v.as_array().is_some_and(|a| a.iter().all(valid))
}

fn record(v: &Value, kind: &str, keys: &[&str]) -> bool {
    fields(v, keys) && v["learning"] == VERSION && v["kind"] == kind
}

pub(crate) fn selection(s: &Value) -> bool {
    record(
        s,
        "selection",
        &[
            "learning",
            "kind",
            "subject",
            "world",
            "domain",
            "previous",
            "action",
            "release_id",
            "review",
            "actor",
            "reason",
        ],
    ) && token(&s["subject"])
        && token(&s["actor"])
        && matches!(s["world"].as_str(), Some("physical" | "simulation"))
        && ["release_id", "domain", "reason"]
            .iter()
            .all(|k| digest(&s[*k]))
        && match s["action"].as_str() {
            Some("seed") => s["previous"].is_null() && s["review"].is_null(),
            Some("promote") => digest(&s["previous"]) && digest(&s["review"]),
            Some("rollback") => digest(&s["previous"]) && s["review"].is_null(),
            _ => false,
        }
}

fn observation(o: &Value) -> bool {
    token(&o["run"]) && digest(&o["evidence"])
}

pub(crate) fn learnable(part: &str) -> bool {
    matches!(part, "memory" | "model" | "skill" | "arbiter" | "planner")
}

fn change(c: &Value) -> bool {
    record(
        c,
        "change",
        &[
            "learning",
            "kind",
            "parent",
            "candidate",
            "part",
            "author",
            "method",
            "practice",
            "plan",
            "holdout",
        ],
    ) && c["part"].as_str().is_some_and(learnable)
        && token(&c["author"])
        && ["parent", "candidate", "method", "plan"]
            .iter()
            .all(|k| digest(&c[*k]))
        && list(&c["holdout"], digest)
        && list(&c["practice"], |p| {
            fields(p, &["group", "run", "evidence"]) && digest(&p["group"]) && observation(p)
        })
}

fn review(r: &Value) -> bool {
    record(
        r,
        "review",
        &["learning", "kind", "change", "reviewer", "report", "trials"],
    ) && token(&r["reviewer"])
        && digest(&r["change"])
        && digest(&r["report"])
        && list(&r["trials"], |t| {
            fields(t, &["group", "before", "after", "finding"])
                && digest(&t["group"])
                && ["before", "after"]
                    .iter()
                    .all(|k| fields(&t[*k], &["run", "evidence"]) && observation(&t[*k]))
                && matches!(t["finding"].as_str(), Some("pass" | "fail" | "unknown"))
        })
}

// Both inputs must already be validated Lock 1 releases. A change to the
// contract other than the skill revision is outside single-component learning.
pub(crate) fn release(v: &Value) -> bool {
    fields(
        v,
        &["lock", "base", "scope", "parent", "contract", "artifacts"],
    ) && v["lock"] == LOCK_VERSION
        && v["scope"] == SCOPE_VERSION
        && v["base"] == PROTOCOL_VERSION
        && (v["parent"].is_null() || digest(&v["parent"]))
        && token(&v["contract"]["revision"])
        && inventory(&v["artifacts"], BEHAVIOR)
}

fn related(base: &Value, candidate: &Value, part: &Value) -> bool {
    let mut contract = base["contract"].clone();
    let revision = &candidate["contract"]["revision"];
    if part == "skill" && &contract["revision"] == revision {
        return false;
    }
    contract["revision"] = revision.clone();
    candidate["contract"] == contract
        && BEHAVIOR
            .iter()
            .all(|k| (base["artifacts"][*k] != candidate["artifacts"][*k]) == (part == *k))
}

fn split(c: &Value, r: &Value) -> Result<(), &'static str> {
    let holdout = c["holdout"].as_array().ok_or(INVALID)?;
    let practice = c["practice"].as_array().ok_or(INVALID)?;
    let trials = r["trials"].as_array().ok_or(INVALID)?;
    let mut groups: BTreeSet<_> = holdout.iter().map(Value::as_str).collect();
    if groups.is_empty()
        || groups.len() != holdout.len()
        || practice.is_empty()
        || practice
            .iter()
            .any(|p| groups.contains(&p["group"].as_str()))
        || trials.iter().any(|t| !groups.remove(&t["group"].as_str()))
        || !groups.is_empty()
    {
        return Err("invalid_split");
    }
    let mut runs = BTreeSet::new();
    let mut evidence = BTreeSet::new();
    let paired = trials.iter().flat_map(|t| [&t["before"], &t["after"]]);
    for obs in practice.iter().chain(paired) {
        if !runs.insert(obs["run"].as_str()) || !evidence.insert(obs["evidence"].as_str()) {
            return Err("invalid_split");
        }
    }
    Ok(())
}

/// Check structure, history, bindings and trial split, without accepting findings.
pub(crate) fn validate(input: &Value) -> Result<(), &'static str> {
    let s = &input["selection"];
    let base = &input["base"];
    let candidate = &input["candidate"];
    let c = &input["change"];
    let r = &input["review"];
    let past = input["history"].as_array().ok_or(INVALID)?;
    if !fields(
        input,
        &[
            "history",
            "selection",
            "base",
            "candidate",
            "change",
            "review",
        ],
    ) || !selection(s)
        || !past.iter().all(selection)
    {
        return Err(INVALID);
    }
    if s["action"] == "promote" {
        if !release(base) || !release(candidate) || !change(c) || !review(r) {
            return Err(INVALID);
        }
    } else if ![base, candidate, c, r].iter().all(|v| v.is_null()) {
        return Err(INVALID);
    }

    let mut previous = Value::Null;
    for item in past.iter().chain([s]) {
        if item["previous"] != previous {
            return Err("stale_selection");
        }
        previous = Value::from(id(item));
    }
    if past.iter().any(|item| {
        ["world", "subject", "domain"]
            .iter()
            .any(|k| item[*k] != s[*k])
    }) {
        return Err("wrong_domain");
    }
    let Some(latest) = past.last() else {
        return Ok(());
    };
    if s["action"] == "rollback" {
        if latest["release_id"] == s["release_id"]
            || !past.iter().any(|h| h["release_id"] == s["release_id"])
        {
            return Err("unavailable_rollback");
        }
    } else {
        if c["parent"] != s["previous"]
            || latest["release_id"] != id(base)
            || candidate["parent"] != latest["release_id"]
            || c["candidate"] != id(candidate)
            || s["release_id"] != c["candidate"]
            || !related(base, candidate, &c["part"])
        {
            return Err("wrong_lineage");
        }
        if r["change"] != id(c) || s["review"] != id(r) || r["reviewer"] == c["author"] {
            return Err("wrong_review");
        }
        split(c, r)?;
    }
    Ok(())
}

/// Check one proposed selection against a consistent history snapshot. The
/// caller must still append conditionally on the previous selection ID.
pub fn check(input: &Value) -> Result<Digest, &'static str> {
    validate(input)?;
    if input["selection"]["action"] == "promote" {
        let trials = input["review"]["trials"].as_array().ok_or(INVALID)?;
        if trials.iter().any(|t| t["finding"] == "fail") {
            return Err("regression");
        }
        if trials.iter().any(|t| t["finding"] == "unknown") {
            return Err("insufficient_evidence");
        }
    }
    Ok(manifest_id(&input["selection"]))
}
