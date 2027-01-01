//! Capability Set 1. Version the receiver's declared capabilities independently
//! of today's provider checks. Only a fresh Capability 1 snapshot yields a plan.
use super::{Failure, Plan, validate};
use crate::learning;
use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::token;
use serde_json::{Map, Value, json};
use weftlark::Id;

pub const VERSION: &str = "1";
const INVALID: &str = "invalid_revision";
type Reason = &'static str;
type Entries = Map<String, Value>;

fn id(record: &Value) -> String {
    hex(&manifest_id(record))
}

fn reference(v: &Value) -> Value {
    if v.is_null() {
        Value::Null
    } else {
        Value::String(id(v))
    }
}

fn entry(v: &Value) -> bool {
    fields(
        v,
        &[
            "need",
            "criterion",
            "kind",
            "implementation",
            "code",
            "selection",
        ],
    ) && validate::need(&v["need"])
        && v["need"]["kinds"]
            .as_array()
            .is_some_and(|a| a.contains(&v["kind"]))
        && digest(&v["criterion"])
        && digest(&v["implementation"])
        && (v["code"].is_null() || digest(&v["code"]))
        && if v["kind"] == "memory" {
            learning::selection(&v["selection"])
        } else {
            v["selection"].is_null()
        }
}

fn shape(v: &Value) -> bool {
    let scope = &v["scope"];
    fields(
        v,
        &[
            "capability_set",
            "scope",
            "previous",
            "source",
            "entries",
            "withdrawn",
        ],
    ) && v["capability_set"] == VERSION
        && fields(scope, &["subject", "world", "domain"])
        && token(&scope["subject"])
        && matches!(scope["world"].as_str(), Some("simulation" | "physical"))
        && digest(&scope["domain"])
        && ["previous", "source"]
            .iter()
            .all(|k| v[*k].is_null() || digest(&v[*k]))
        && v["entries"]
            .as_object()
            .is_some_and(|items| items.iter().all(|(k, item)| Id::is_token(k) && entry(item)))
        && v["withdrawn"].as_object().is_some_and(|items| {
            (!v["previous"].is_null() || items.is_empty())
                && items
                    .iter()
                    .all(|(k, why)| Id::is_token(k) && digest(why) && v["entries"][k].is_null())
        })
}

fn entries(v: &Value) -> Result<&Entries, Reason> {
    let items = v["entries"].as_object().ok_or(INVALID)?;
    for item in items.values() {
        let s = &item["selection"];
        if !s.is_null()
            && ["subject", "world", "domain"]
                .iter()
                .any(|k| s[*k] != v["scope"][*k])
        {
            return Err("wrong_selection");
        }
    }
    Ok(items)
}

// Only the requested contract is fixed here. Installation and review of the
// implementation are separate decisions, tied to the full revision ID.
fn policy_id(revision: &Value, items: &Entries) -> String {
    let targets: Entries = items
        .iter()
        .map(|(name, item)| {
            (
                name.clone(),
                json!({"need":item["need"], "criterion":item["criterion"]}),
            )
        })
        .collect();
    id(&json!({
        "capability_set":VERSION, "scope":revision["scope"], "previous":revision["previous"],
        "source":revision["source"], "entries":targets, "withdrawn":revision["withdrawn"]
    }))
}

fn compare(input: &Value, policy: &str) -> Result<Value, Reason> {
    let (previous, source, revision) = (&input["previous"], &input["source"], &input["revision"]);
    if !fields(input, &["previous", "source", "revision"])
        || !shape(revision)
        || [previous, source].iter().any(|v| !v.is_null() && !shape(v))
    {
        return Err(INVALID);
    }
    let empty = Entries::new();
    let current = entries(revision)?;
    let old = if previous.is_null() {
        &empty
    } else {
        entries(previous)?
    };
    let donor = if source.is_null() {
        &empty
    } else {
        entries(source)?
    };
    if revision["previous"] != reference(previous)
        || (!previous.is_null() && previous["scope"] != revision["scope"])
    {
        return Err("stale_revision");
    }
    if revision["source"] != reference(source)
        || (!source.is_null() && source["scope"] == revision["scope"])
    {
        return Err("wrong_source");
    }

    let withdrawn = revision["withdrawn"].as_object().ok_or(INVALID)?;
    let mut changes = Entries::new();
    for name in old.keys().filter(|k| !current.contains_key(*k)) {
        if !withdrawn.contains_key(name) {
            return Err("wrong_withdrawal");
        }
        changes.insert(name.clone(), "retired".into());
    }
    if withdrawn.len() != changes.len() {
        return Err("wrong_withdrawal");
    }
    if policy_id(revision, current) != policy {
        return Err("wrong_policy");
    }
    for (name, item) in current {
        let change = match old.get(name) {
            None => "added",
            Some(before) if before == item => "unchanged",
            Some(before)
                if before["need"] != item["need"] || before["criterion"] != item["criterion"] =>
            {
                "redefined"
            }
            Some(_) => "updated",
        };
        changes.insert(name.clone(), change.into());
    }
    let mut source_only: Vec<_> = donor.keys().filter(|k| !current.contains_key(*k)).collect();
    source_only.sort_unstable();
    Ok(json!({"error":null,"revision_id":id(revision),"changes":changes,"source_only":source_only}))
}

/// Compare with the local predecessor. A donor never defines local obligations.
/// The host supplies the policy ID and authenticates the two history references.
pub fn review(input: &Value, policy: &str) -> Value {
    compare(input, policy).unwrap_or_else(|e| {
        json!({
            "error":e, "revision_id":null, "changes":null, "source_only":null
        })
    })
}

#[derive(Debug, PartialEq, Eq)]
pub enum MatchFailure {
    Revision(&'static str),
    Capability(Failure),
}

/// Resolve against an independently approved revision and a live scope pin.
/// The host must bind the subject and domain to this scope, verify the criterion
/// and recheck current selections. The plan confers no execution authority.
pub fn resolve(input: &Value, revision_id: &str, scope_id: &str) -> Result<Plan, MatchFailure> {
    use MatchFailure::{Capability, Revision};
    let (v, name, snapshot) = (&input["revision"], &input["name"], &input["snapshot"]);
    if !fields(input, &["revision", "name", "snapshot"]) || !token(name) || !shape(v) {
        return Err(Revision(INVALID));
    }
    let items = entries(v).map_err(Revision)?;
    if id(v) != revision_id {
        return Err(Revision("stale_revision"));
    }
    let wanted = items
        .get(name.as_str().ok_or(Revision(INVALID))?)
        .ok_or(Revision("unlisted"))?;
    let plan = super::resolve(snapshot).map_err(Capability)?;
    if plan.record()["scope"] != scope_id || v["scope"]["world"] != snapshot["scope"]["world"] {
        return Err(Revision("wrong_scope"));
    }
    if snapshot["goal"] != wanted["need"] {
        return Err(Revision("wrong_goal"));
    }
    let root = plan.record()["steps"][0]["provider"]
        .as_str()
        .ok_or(Revision(INVALID))?;
    let offer = &snapshot["offers"][root];
    if offer["kind"] != wanted["kind"]
        || offer["implementation"] != wanted["implementation"]
        || offer["selection"] != reference(&wanted["selection"])
    {
        return Err(Revision("wrong_implementation"));
    }
    Ok(plan)
}

pub fn match_reply(input: &Value, revision_id: &str, scope_id: &str) -> Value {
    match resolve(input, revision_id, scope_id) {
        Ok(plan) => super::answer(Ok(plan)),
        Err(MatchFailure::Capability(error)) => super::answer(Err(error)),
        Err(MatchFailure::Revision(e)) => {
            json!({"error":e,"reasons":[],"plan":null,"plan_id":null})
        }
    }
}
