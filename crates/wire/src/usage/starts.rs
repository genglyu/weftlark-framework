//! The guard interval stated by a writer can be internally consistent and
//! still begin too late for the task. Compare it with a separate local record.
use super::{GUARDED_VERSION, guard_seal, hash, intent, optional, review_v2};
use crate::Names;
use crate::lock::{fields, manifest_id};
use crate::parse::{grade, grade_name, parse, time, token};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Grade::{self, Fail, Pass, Unknown};
use weftlark::{Digest, Id};

fn projection(record: &Value) -> Option<Digest> {
    let mut base = record.clone();
    base.as_object_mut()?.remove("guards")?;
    Some(manifest_id(&base))
}

/// Identify the task-side projection of a strictly decoded Use 2 intent.
/// This omits the guard declarations so the task can require a missing
/// guard or an earlier start. Always approve and verify the full intent too.
pub fn candidate_id(record: &Value) -> Option<Digest> {
    let mut installed = intent(record, &mut Names::default(), GUARDED_VERSION)?;
    super::GuardedAttempt::new(installed.window, &mut installed.rules, &installed.guards)?;
    projection(record)
}

// Only evidence available by first use can affect this decision. In
// particular, never inspect the eventual write receipt or watch history.
fn reserved(record: &Value, key: Digest, first: Option<&Value>) -> Option<BTreeSet<Digest>> {
    let full = manifest_id(record);
    let mut ids = BTreeSet::from([key, full]);
    for field in ["pin", "plan", "action", "membership"] {
        if !record[field].is_null() {
            ids.insert(hash(&record[field])?);
        }
    }
    for item in record["requirements"].as_object()?.values() {
        ids.insert(hash(&item["mapping"])?);
    }
    for (name, item) in record["guards"].as_object()? {
        ids.insert(guard_seal(&full, name));
        ids.insert(manifest_id(item));
        ids.insert(hash(&item["contract"])?);
    }
    if let Some(check) = first {
        for item in check["facts"].as_object()?.values() {
            ids.insert(hash(&item["evidence"])?);
            if let Some(mapping) = optional(&item["mapping"], hash)? {
                ids.insert(mapping);
            }
        }
        for item in check["coverage"].as_object()?.values() {
            ids.insert(hash(&item["proof"])?);
            ids.insert(hash(&item["seal"])?);
        }
    }
    Some(ids)
}

// Both callers have already validated the original intent before adding this
// veto. The installer has no arriving reports and supplies its own clock.
pub(crate) fn check_starts(
    record: &Value,
    starts: &Value,
    now: u64,
    first: Option<&Value>,
) -> Option<(Grade, BTreeMap<String, &'static str>)> {
    let declared = record["guards"].as_object()?;
    let key = projection(record)?;
    let (same, required) = if starts.is_null() {
        (true, None)
    } else {
        if !fields(starts, &["candidate", "guards"]) {
            return None;
        }
        (
            hash(&starts["candidate"])? == key,
            Some(starts["guards"].as_object()?),
        )
    };
    let ids = reserved(record, key, first)?;
    let mut result = BTreeMap::new();
    let mut overall = Pass;
    for (name, spec) in required.into_iter().flatten() {
        if !Id::is_token(name)
            || !fields(spec, &["source", "mode", "required_from_ns", "basis"])
            || !token(&spec["source"])
            || !matches!(spec["mode"].as_str()?, "atomic" | "interlock" | "invariant")
        {
            return None;
        }
        let start = optional(&spec["required_from_ns"], time)?;
        let basis = optional(&spec["basis"], hash)?;
        let outcome = match declared.get(name) {
            None => Fail,
            Some(guard) => {
                let since = time(&guard["since_ns"])?;
                let accepted = time(&record["accepted_ns"])?;
                if !same
                    || spec["mode"] != guard["mode"]
                    || spec["source"] != guard["source"]
                    || basis.is_some_and(|id| ids.contains(&id))
                    || start.is_some_and(|t| {
                        t > now || t < since || (name == "authority" && t != accepted)
                    })
                {
                    Fail
                } else if start.is_none() || basis.is_none() {
                    Unknown
                } else {
                    Pass
                }
            }
        };
        overall = overall.and(outcome);
        result.insert(name.clone(), grade_name(outcome));
    }
    for name in declared
        .keys()
        .filter(|name| required.is_none_or(|m| !m.contains_key(*name)))
    {
        let outcome = if same { Unknown } else { Fail };
        overall = overall.and(outcome);
        result.insert(name.clone(), grade_name(outcome));
    }
    Some((overall, result))
}

/// Compare an offline `{packet, starts}` pair. Preserve all original Use 2
/// findings, even when the task evidence vetoes the first check.
pub fn review_starts(input: &Value) -> Option<Value> {
    if !fields(input, &["packet", "starts"]) {
        return None;
    }
    let packet = &input["packet"];
    let wire = review_v2(packet)?;
    let check = &packet["first"];
    let (starts, conditions) = check_starts(
        &packet["intent"],
        &input["starts"],
        time(&check["at_ns"])?,
        Some(check),
    )?;
    let first = starts.and(grade(&wire["first"]["verdict"])?);
    Some(
        json!({"error":null, "wire":wire,"conditions":conditions,"starts":grade_name(starts),"first":grade_name(first)}),
    )
}

/// Decode a strict offline pair. A provided task record still needs an
/// authenticated origin independent of the writer before operational use.
pub fn reply_starts(line: &mut [u8]) -> Value {
    parse(line)
        .and_then(|v| review_starts(&v))
        .unwrap_or_else(|| json!({"error":"invalid_starts"}))
}
