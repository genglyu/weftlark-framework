//! Comparison 1 replays the conditions of a Learning 1 promotion outside
//! the control loop. The receiver supplies the trusted plan and verifies
//! original observations, independent grading and the time conversion.
use crate::learning;
use crate::lock::{digest, fields, hex, is_digest, manifest_id};
use crate::parse::{grade, grade_name, time, token};
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::{Digest, Grade, Id};

pub const VERSION: &str = "1";
const INVALID: &str = "invalid_comparison";
type Table = Map<String, Value>;
type Decision = Result<Digest, &'static str>;

/// A denied selection can still carry the evidence for the next iteration.
#[derive(Debug)]
pub struct Review {
    pub decision: Decision,
    /// One entry per planned group, or null if structure or references failed.
    pub groups: Value,
}

impl Review {
    pub fn reply(&self) -> Value {
        json!({
            "error":self.decision.err(),
            "accepted":self.decision.ok().as_ref().map(hex),
            "groups":self.groups,
        })
    }
}

fn named(v: &Value, valid: impl Fn(&Value) -> bool) -> bool {
    v.as_object().is_some_and(|t| {
        t.iter()
            .all(|(name, item)| Id::is_token(name) && valid(item))
    })
}

fn plan_group(v: &Value) -> bool {
    fields(v, &["kind", "checks", "limits"])
        && matches!(v["kind"].as_str(), Some("holdout" | "regression"))
        && named(&v["checks"], |mode| {
            matches!(mode.as_str(), Some("must" | "keep" | "gain"))
        })
        && v["checks"]
            .as_object()
            .is_some_and(|t| t.values().any(|m| m != "keep"))
        && named(&v["limits"], |limit| time(limit).is_some())
}

fn effective(v: &Value) -> Option<Grade> {
    if v.is_null() || v == "skipped" {
        return Some(Grade::Unknown);
    }
    if !fields(v, &["grade", "start", "sample", "ready", "end"]) {
        return None;
    }
    let measured = grade(&v["grade"])?;
    let (start, end) = (time(&v["start"])?, time(&v["end"])?);
    let (sample, ready) = (time(&v["sample"])?, time(&v["ready"])?);
    if measured == Grade::Unknown || start > end || sample > ready {
        return None;
    }
    Some(if sample < start || ready > end {
        Grade::Unknown
    } else {
        measured
    })
}

fn side(v: &Value) -> bool {
    fields(v, &["run", "evidence", "checks", "costs"])
        && token(&v["run"])
        && digest(&v["evidence"])
        && named(&v["checks"], |x| effective(x).is_some())
        && named(&v["costs"], |x| x.is_null() || time(x).is_some())
}

fn same_keys(a: &Value, b: &Value) -> bool {
    match (a.as_object(), b.as_object()) {
        (Some(a), Some(b)) => a.len() == b.len() && a.keys().all(|k| b.contains_key(k)),
        _ => false,
    }
}

struct Linked<'a> {
    selection: &'a Value,
    plan: &'a Table,
    pairs: &'a Table,
    trials: BTreeMap<&'a str, &'a Value>,
}

fn linked<'a>(input: &'a Value, expected_plan: &str) -> Result<Linked<'a>, &'static str> {
    let packet = &input["learning"];
    if !fields(input, &["learning", "plan", "report"]) || packet["selection"]["action"] != "promote"
    {
        return Err(INVALID);
    }
    learning::validate(packet)?;
    let (change, review) = (&packet["change"], &packet["review"]);
    let (plan, report) = (&input["plan"], &input["report"]);
    let groups = plan["groups"].as_object().ok_or(INVALID)?;
    let pairs = report["groups"].as_object().ok_or(INVALID)?;
    if !fields(plan, &["comparison", "criteria", "groups"])
        || plan["comparison"] != VERSION
        || !digest(&plan["criteria"])
        || groups.is_empty()
        || !groups
            .iter()
            .all(|(key, v)| is_digest(key) && plan_group(v))
        || !fields(report, &["comparison", "change", "groups"])
        || report["comparison"] != VERSION
        || !digest(&report["change"])
        || !pairs.iter().all(|(key, pair)| {
            is_digest(key)
                && fields(pair, &["before", "after"])
                && side(&pair["before"])
                && side(&pair["after"])
        })
    {
        return Err(INVALID);
    }

    // Learning 1 already proved that the trial keys cover the holdout exactly.
    let mut trials = BTreeMap::new();
    for t in review["trials"].as_array().ok_or(INVALID)? {
        trials.insert(t["group"].as_str().ok_or(INVALID)?, t);
    }
    if change["plan"] != expected_plan
        || hex(&manifest_id(plan)) != expected_plan
        || groups.values().filter(|g| g["kind"] == "holdout").count() != trials.len()
        || trials
            .keys()
            .any(|k| groups.get(*k).is_none_or(|g| g["kind"] != "holdout"))
    {
        return Err("wrong_plan");
    }
    if review["report"] != hex(&manifest_id(report))
        || report["change"] != review["change"]
        || !same_keys(&plan["groups"], &report["groups"])
    {
        return Err("wrong_report");
    }
    for (key, pair) in pairs {
        let group = &groups[key];
        for which in ["before", "after"] {
            let record = &pair[which];
            if !same_keys(&group["checks"], &record["checks"])
                || !same_keys(&group["limits"], &record["costs"])
                || trials.get(key.as_str()).is_some_and(|trial| {
                    ["run", "evidence"]
                        .iter()
                        .any(|k| record[*k] != trial[which][*k])
                })
            {
                return Err("wrong_report");
            }
        }
    }
    let mut runs = BTreeSet::new();
    let mut evidence = BTreeSet::new();
    let practice = change["practice"].as_array().ok_or(INVALID)?;
    for obs in practice
        .iter()
        .chain(pairs.values().flat_map(|p| [&p["before"], &p["after"]]))
    {
        if !runs.insert(obs["run"].as_str()) || !evidence.insert(obs["evidence"].as_str()) {
            return Err("invalid_split");
        }
    }
    Ok(Linked {
        selection: &packet["selection"],
        plan: groups,
        pairs,
        trials,
    })
}

fn compare(mode: &Value, before: Grade, after: Grade) -> Grade {
    use Grade::{Fail, Pass, Unknown};
    match (mode.as_str(), before, after) {
        (Some("must"), _, result) => result,
        (_, Unknown, _) | (_, _, Unknown) => Unknown,
        (Some("keep"), Pass, Fail) => Fail,
        (Some("keep"), _, _) | (Some("gain"), Fail, Pass) => Pass,
        _ => Fail,
    }
}

fn cost(limit: &Value, before: &Value, after: &Value) -> Grade {
    match (time(limit), time(after)) {
        (Some(cap), Some(n)) if n > cap => Grade::Fail,
        (Some(_), Some(_)) if !before.is_null() => Grade::Pass,
        _ => Grade::Unknown,
    }
}

fn assess(records: Linked<'_>) -> Result<Review, &'static str> {
    let mut groups = Table::new();
    let mut overall = Grade::Pass;
    let mut conflict = false;
    for (key, rule) in records.plan {
        let pair = &records.pairs[key];
        let (before, after) = (&pair["before"], &pair["after"]);
        let mut checks = Table::new();
        let mut limits = Table::new();
        let mut finding = Grade::Pass;
        for (k, mode) in rule["checks"].as_object().ok_or(INVALID)? {
            let result = compare(
                mode,
                effective(&before["checks"][k]).ok_or(INVALID)?,
                effective(&after["checks"][k]).ok_or(INVALID)?,
            );
            checks.insert(k.clone(), Value::from(grade_name(result)));
            finding = finding.and(result);
        }
        for (k, cap) in rule["limits"].as_object().ok_or(INVALID)? {
            let result = cost(cap, &before["costs"][k], &after["costs"][k]);
            limits.insert(k.clone(), Value::from(grade_name(result)));
            finding = finding.and(result);
        }
        overall = overall.and(finding);
        let finding = grade_name(finding);
        conflict |= records
            .trials
            .get(key.as_str())
            .is_some_and(|t| t["finding"] != finding);
        groups.insert(
            key.clone(),
            json!({"finding":finding,"checks":checks,"limits":limits}),
        );
    }
    let decision = match overall {
        _ if conflict => Err("wrong_finding"),
        Grade::Fail => Err("regression"),
        Grade::Unknown => Err("insufficient_evidence"),
        Grade::Pass => Ok(manifest_id(records.selection)),
    };
    Ok(Review {
        decision,
        groups: Value::Object(groups),
    })
}

/// Check a proposed promotion. Never obtain the expected plan from the candidate.
/// Persist only a successful decision, conditional on the same policy and head.
pub fn check(input: &Value, expected_plan: &str) -> Review {
    linked(input, expected_plan)
        .and_then(assess)
        .unwrap_or_else(|error| Review {
            decision: Err(error),
            groups: Value::Null,
        })
}
