//! Offline example for selecting parents for further practice. One batch covers
//! one receiver context, task and frozen measurement plan. No deployment result.
use super::{all, digest, fields, id, refs, token};
use crate::lock::is_digest;
use crate::parse::grade;
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::{Grade, Id};

const INVALID: &str = "invalid_batch";
const TRIAL: &str = "wrong_trial";

fn ordered(v: &Value, valid: fn(&Value) -> bool) -> bool {
    v.as_array().is_some_and(|a| {
        a.iter().all(valid) && a.windows(2).all(|pair| pair[0].as_str() < pair[1].as_str())
    })
}

fn candidate(v: &Value) -> bool {
    fields(v, &["parents", "method", "artifact"])
        && ordered(&v["parents"], digest)
        && refs(v, &["method", "artifact"])
}

fn trial(v: &Value) -> bool {
    fields(v, &["on", "candidate", "evidence", "constraint", "losses"])
        && refs(v, &["on", "candidate", "evidence"])
        && grade(&v["constraint"]).is_some()
        && v["losses"].as_object().is_some_and(|m| {
            m.iter().all(|(name, n)| {
                Id::is_token(name)
                    && (n.is_null() || n.as_u64().is_some_and(|x| u32::try_from(x).is_ok()))
            })
        })
}

fn strictly_better(other: &[u64], current: &[u64]) -> bool {
    other != current && other.iter().zip(current).all(|(a, b)| a <= b)
}

fn evaluate(input: &Value) -> Result<Value, &'static str> {
    let req = &input["request"];
    let goals = req["objectives"].as_array().ok_or(INVALID)?;
    let candidates = req["candidates"].as_object().ok_or(INVALID)?;
    if !fields(input, &["request", "trials"])
        || !fields(
            req,
            &[
                "family",
                "context",
                "task",
                "plan",
                "objectives",
                "parents",
                "candidates",
            ],
        )
        || !refs(req, &["family", "context", "task", "plan"])
        || !ordered(&req["parents"], digest)
        || goals.is_empty()
        || !ordered(&req["objectives"], token)
        || candidates.is_empty()
        || !candidates.iter().all(|(k, v)| is_digest(k) && candidate(v))
        || !all(&input["trials"], trial)
    {
        return Err(INVALID);
    }

    let parents: BTreeSet<_> = req["parents"]
        .as_array()
        .ok_or(INVALID)?
        .iter()
        .filter_map(Value::as_str)
        .collect();
    for (key, child) in candidates {
        if id(child) != *key
            || parents.contains(key.as_str())
            || !all(&child["parents"], |p| {
                p.as_str().is_some_and(|k| parents.contains(k))
            })
        {
            return Err("wrong_lineage");
        }
    }

    let on = id(req);
    let mut evidence = BTreeSet::new();
    let mut seen = BTreeSet::new();
    let mut eligible = BTreeMap::new();
    let mut results: Map<String, Value> = candidates
        .keys()
        .map(|k| (k.clone(), "unknown".into()))
        .collect();
    for record in input["trials"].as_array().ok_or(INVALID)? {
        let key = record["candidate"].as_str().ok_or(TRIAL)?;
        let losses = record["losses"].as_object().ok_or(TRIAL)?;
        if record["on"] != on
            || !candidates.contains_key(key)
            || !seen.insert(key)
            || !evidence.insert(record["evidence"].as_str())
            || losses.len() != goals.len()
        {
            return Err(TRIAL);
        }
        let mut scores = Vec::with_capacity(goals.len());
        for goal in goals {
            let value = losses.get(goal.as_str().ok_or(TRIAL)?).ok_or(TRIAL)?;
            if let Some(score) = value.as_u64() {
                scores.push(score);
            }
        }
        match grade(&record["constraint"]) {
            Some(Grade::Fail) => results[key] = "failed".into(),
            Some(Grade::Pass) if scores.len() == goals.len() => {
                eligible.insert(key, scores);
            }
            _ => {}
        }
    }
    // Keep ties and trade-offs. A failed or unmeasured trial cannot dominate.
    for (key, scores) in &eligible {
        let dominated = eligible
            .values()
            .any(|other| strictly_better(other, scores));
        results[*key] = if dominated { "dominated" } else { "retain" }.into();
    }
    Ok(json!({"error":null, "on":on, "results":results}))
}

/// Nominate the non-dominated candidates for another round of practice. Supply
/// a trusted roster, parent history, trials and objective definitions. The host
/// limits workload (quadratic in the number of eligible candidates).
pub fn review(input: &Value) -> Value {
    evaluate(input).unwrap_or_else(|e| json!({"error":e,"on":null,"results":null}))
}

fn sequence(input: &Value) -> Result<Vec<Value>, &'static str> {
    let batches = input
        .as_array()
        .filter(|seq| !seq.is_empty())
        .ok_or("invalid_series")?;
    let first = &batches[0]["request"];
    let mut rounds = Vec::with_capacity(batches.len());
    let mut retained = BTreeSet::new();
    let mut seen = BTreeSet::new();
    let mut evidence = BTreeSet::new();
    for batch in batches {
        let result = evaluate(batch)?;
        let req = &batch["request"];
        if ["family", "context", "task", "plan", "objectives"]
            .iter()
            .any(|k| req[*k] != first[*k])
        {
            return Err("wrong_cohort");
        }
        let candidates = req["candidates"].as_object().ok_or(INVALID)?;
        if !all(&req["parents"], |p| {
            p.as_str().is_some_and(|id| retained.contains(id))
        }) || !candidates.keys().all(|id| seen.insert(id))
        {
            return Err("wrong_parent");
        }
        if !all(&batch["trials"], |t| {
            evidence.insert(t["evidence"].as_str())
        }) {
            return Err("reused_evidence");
        }
        retained.clear();
        for id in candidates.keys() {
            if result["results"][id] == "retain" {
                retained.insert(id.as_str());
            }
        }
        rounds.push(result);
    }
    Ok(rounds)
}

/// Review a complete practice line from its roots. An offspring may reuse
/// an artifact, but its ancestry and evaluation evidence must be distinct.
/// A context change starts a separate line and requires fresh local trials.
pub fn review_series(input: &Value) -> Value {
    match sequence(input) {
        Ok(rounds) => json!({"error":null,"rounds":rounds}),
        Err(e) => json!({"error":e,"rounds":null}),
    }
}
