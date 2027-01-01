//! Receiver-side Identification 1. All data here is offline.
//!
//! The host opens original records, tests identifiability and joint uncertainty,
//! and owns the clock, revocation, budgets and acquisition identities. A recipe
//! cannot attest to its own fitness. Even Compare grants no execution or adoption.
use crate::harness::{Assessment, Next};
use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, parse, positive, time, token};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use weftlark::{Digest, Id, MAX_TIME};

#[derive(Debug, PartialEq, Eq)]
#[must_use]
pub enum Decision {
    Invalid,
    Discard(&'static str),
    Review(&'static str),
    Observe(&'static str),
    Compare(Digest),
}

impl Decision {
    pub fn answer(&self) -> Value {
        let (next, reason, candidate) = match self {
            Self::Invalid => ("invalid", "invalid_identification", None),
            Self::Discard(r) => ("discard", *r, None),
            Self::Review(r) => ("review", *r, None),
            Self::Observe(r) => ("observe", *r, None),
            Self::Compare(id) => ("compare", "ready", Some(hex(id))),
        };
        json!({"next": next, "reason": reason, "candidate": candidate})
    }
}

fn integer(v: &Value) -> Option<i32> {
    i32::try_from(v.as_i64()?).ok()
}

fn parameter(spec: &Value) -> bool {
    let Some([owner, unit, low, high]) = spec.as_array().map(Vec::as_slice) else {
        return false;
    };
    matches!(owner.as_str(), Some("body" | "environment"))
        && token(unit)
        && matches!((integer(low), integer(high)), (Some(lo), Some(hi)) if lo <= hi)
}

fn valid_plan(p: &Value) -> bool {
    fields(
        p,
        &[
            "identification",
            "attempt",
            "assessment",
            "family",
            "method",
            "criterion",
            "issued_ns",
            "until_ns",
            "probes",
            "witnesses",
            "parameters",
        ],
    ) && p["identification"] == "1"
        && token(&p["attempt"])
        && ["assessment", "family", "method", "criterion"]
            .iter()
            .all(|&k| digest(&p[k]))
        && matches!((time(&p["issued_ns"]), time(&p["until_ns"])), (Some(lo), Some(hi)) if lo < hi)
        && positive(&p["probes"])
        && positive(&p["witnesses"])
        && p["parameters"].as_object().is_some_and(|m| {
            !m.is_empty() && m.iter().all(|(k, v)| Id::is_token(k) && parameter(v))
        })
}

fn valid_fit(fit: &Value, specs: &Value) -> bool {
    fields(
        fit,
        &[
            "plan",
            "samples",
            "values",
            "identifiable",
            "envelope",
            "evidence",
        ],
    ) && digest(&fit["plan"])
        && digest(&fit["evidence"])
        && grade(&fit["identifiable"]).is_some()
        && grade(&fit["envelope"]).is_some()
        && fit["samples"]
            .as_array()
            .is_some_and(|s| s.iter().all(digest))
        && (fit["values"].is_null()
            || fit["values"].as_object().is_some_and(|values| {
                values.len() == specs.as_object().unwrap().len()
                    && values
                        .iter()
                        .all(|(k, v)| specs.get(k).is_some() && integer(v).is_some())
            }))
}

fn valid_check(check: &Value) -> bool {
    fields(check, &["fit", "sample", "result"])
        && digest(&check["fit"])
        && digest(&check["sample"])
        && grade(&check["result"]).is_some()
}

fn in_window(plan: &Value, now: u64) -> bool {
    (time(&plan["issued_ns"]).unwrap()..time(&plan["until_ns"]).unwrap()).contains(&now)
}

// Call only after checking the entire shape. The order is part of the protocol.
fn decide(plan: &Value, plan_id: &str, fit: &Value, checks: &[Value]) -> Decision {
    use Decision::*;
    if fit["plan"] != plan_id {
        return Discard("wrong_plan");
    }
    let fit_id = hex(&manifest_id(fit));
    if checks.iter().any(|c| c["fit"] != fit_id) {
        return Discard("wrong_fit");
    }
    let samples = fit["samples"].as_array().unwrap();
    let probes = plan["probes"].as_u64().unwrap();
    let witnesses = plan["witnesses"].as_u64().unwrap();
    if samples.len() as u64 > probes || checks.len() as u64 > witnesses {
        return Discard("budget");
    }
    let mut seen = BTreeSet::new();
    if samples
        .iter()
        .chain(checks.iter().map(|c| &c["sample"]))
        .any(|s| !seen.insert(s.as_str().unwrap()))
    {
        return Discard("reused_sample");
    }
    if checks.iter().any(|c| c["result"] == "fail") {
        return Review("contradicted");
    }
    if fit["envelope"] == "fail" {
        return Review("outside_envelope");
    }
    if let Some(values) = fit["values"].as_object() {
        for (name, value) in values {
            let spec = &plan["parameters"][name];
            let bounds = integer(&spec[2]).unwrap()..=integer(&spec[3]).unwrap();
            if !bounds.contains(&integer(value).unwrap()) {
                return Review("out_of_range");
            }
        }
    }
    if (samples.len() as u64) < probes {
        return Observe("missing_probe");
    }
    if fit["identifiable"] != "pass" {
        return Observe("unidentifiable");
    }
    if fit["values"].is_null() {
        return Observe("missing_fit");
    }
    if fit["envelope"] == "unknown" {
        return Observe("uncertain");
    }
    if (checks.len() as u64) < witnesses || checks.iter().any(|c| c["result"] == "unknown") {
        return Observe("missing_witness");
    }
    Compare(manifest_id(&json!({
        "plan": plan_id, "fit": fit_id, "checks": hex(&manifest_id(&json!(checks)))
    })))
}

/// Replay a receiver's completed transcript. For bytes use `reply` to catch duplicate keys.
pub fn review(packet: &Value) -> Decision {
    let plan = &packet["plan"];
    let fit = &packet["fit"];
    let current = &packet["current"];
    let Some(now) = time(&packet["now_ns"]) else {
        return Decision::Invalid;
    };
    let Some(checks) = packet["checks"].as_array() else {
        return Decision::Invalid;
    };
    if !fields(packet, &["plan", "current", "now_ns", "fit", "checks"])
        || !valid_plan(plan)
        || !(current.is_null() || digest(current))
        || !valid_fit(fit, &plan["parameters"])
        || !checks.iter().all(valid_check)
    {
        return Decision::Invalid;
    }
    let id = hex(&manifest_id(plan));
    if current != &id {
        return Decision::Discard("obsolete_plan");
    }
    if !in_window(plan, now) {
        return Decision::Discard("outside_window");
    }
    decide(plan, &id, fit, checks)
}

pub fn reply(bytes: &mut [u8]) -> Value {
    parse(bytes)
        .as_ref()
        .map_or(Decision::Invalid, review)
        .answer()
}

/// A receiver-approved attempt. The host must reserve the attempt exactly once
/// and retire it on revocation or loss of continuity, including across restarts.
#[derive(Debug)]
pub struct Study {
    plan: Value,
    id: Digest,
    opened: u64,
}

impl Study {
    /// `approved` comes from the receiving host, independently of the worker.
    pub fn open(
        plan: Value,
        approved: Digest,
        assessment: &Assessment,
        now_ns: u64,
    ) -> Result<Self, Decision> {
        if !valid_plan(&plan) || now_ns > MAX_TIME {
            return Err(Decision::Invalid);
        }
        let study = Self {
            id: manifest_id(&plan),
            plan,
            opened: now_ns,
        };
        study.recheck(assessment, approved, now_ns)?;
        Ok(study)
    }

    fn recheck(&self, assessment: &Assessment, approved: Digest, now: u64) -> Result<(), Decision> {
        if self.id != approved
            || assessment.next() != Next::Fit
            || self.plan["assessment"] != hex(&assessment.id())
        {
            return Err(Decision::Discard("obsolete_plan"));
        }
        if now < self.opened {
            return Err(Decision::Discard("clock_regressed"));
        }
        if !in_window(&self.plan, now) {
            return Err(Decision::Discard("outside_window"));
        }
        Ok(())
    }

    /// Only a complete, identifiable fit within the host's envelope may proceed.
    /// Record predictions against the returned ID before opening fresh witnesses.
    pub fn freeze(self, fit: Value) -> Result<Frozen, Decision> {
        if !valid_fit(&fit, &self.plan["parameters"]) {
            return Err(Decision::Invalid);
        }
        match decide(&self.plan, &hex(&self.id), &fit, &[]) {
            Decision::Observe("missing_witness") => Ok(Frozen { study: self, fit }),
            other => Err(other),
        }
    }
}

/// Immutable fitted group. No setter and no path from validation back into fitting.
#[derive(Debug)]
pub struct Frozen {
    study: Study,
    fit: Value,
}

impl Frozen {
    pub fn id(&self) -> Digest {
        manifest_id(&self.fit)
    }

    pub fn values(&self) -> &Value {
        &self.fit["values"]
    }

    /// Consume the fit at the host's final serialized check. Supply None on
    /// revocation, uncertain continuity or a missing current assessment.
    pub fn finish(
        self,
        current: Option<(&Assessment, Digest)>,
        now_ns: u64,
        checks: Vec<Value>,
    ) -> Decision {
        if now_ns > MAX_TIME || !checks.iter().all(valid_check) {
            return Decision::Invalid;
        }
        let Some((assessment, approved)) = current else {
            return Decision::Discard("obsolete_plan");
        };
        if let Err(reason) = self.study.recheck(assessment, approved, now_ns) {
            return reason;
        }
        decide(&self.study.plan, &hex(&self.study.id), &self.fit, &checks)
    }
}
