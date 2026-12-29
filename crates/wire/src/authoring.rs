//! Authoring 1 handoff. The receiver supplies the live offer, selection and
//! measured inventory. A proposal never grants execution or changes history.

use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::token;
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::{Digest, Id};

const INVALID: &str = "invalid_authoring";

fn offer(v: &Value) -> bool {
    fields(
        v,
        &["authoring", "parent", "part", "format", "brief", "inputs"],
    ) && v["authoring"] == "1"
        && matches!(
            v["part"].as_str(),
            Some("skill" | "memory" | "model" | "planner" | "arbiter")
        )
        && token(&v["format"])
        && ["parent", "brief", "inputs"].iter().all(|k| digest(&v[*k]))
}

fn artifact(v: &Value) -> Result<&str, &'static str> {
    v.as_str().filter(|_| digest(v)).ok_or(INVALID)
}

/// Return the proposal ID for offline inspection only. Check the payload
/// semantics separately and never interpret attachment labels as paths.
pub fn check(v: &Value) -> Result<Digest, &'static str> {
    let job = &v["offer"];
    let p = &v["proposal"];
    if !fields(v, &["offer", "proposal", "current", "inventory"])
        || !offer(job)
        || !digest(&v["current"])
        || !fields(
            p,
            &[
                "authoring",
                "offer",
                "format",
                "payload",
                "tools",
                "knowledge",
            ],
        )
        || p["authoring"] != "1"
        || !digest(&p["offer"])
        || !token(&p["format"])
    {
        return Err(INVALID);
    }
    let mut expected = BTreeSet::from([artifact(&p["payload"])?]);
    for role in ["tools", "knowledge"] {
        for (name, value) in p[role].as_object().ok_or(INVALID)? {
            if !Id::is_token(name) || matches!(name.as_str(), "." | "..") {
                return Err(INVALID);
            }
            expected.insert(artifact(value)?);
        }
    }
    let inventory = v["inventory"].as_array().ok_or(INVALID)?;
    let actual = inventory
        .iter()
        .map(artifact)
        .collect::<Result<BTreeSet<_>, _>>()?;
    if job["parent"] != v["current"] {
        return Err("stale_selection");
    }
    if p["offer"] != hex(&manifest_id(job)) {
        return Err("wrong_offer");
    }
    if job["format"] != p["format"] {
        return Err("wrong_format");
    }
    if actual.len() != inventory.len() || actual != expected {
        return Err("artifact_mismatch");
    }
    Ok(manifest_id(p))
}
