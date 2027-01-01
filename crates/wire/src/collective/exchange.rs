//! Offline comparison of synchronous practice histories (protocol/examples/learning/exchange.md).
//! A report describes the inputs delivered to each learner, not whether they
//! were useful. The caller verifies the underlying records and pins the plan.
use super::{digest, fields, id, refs};
use crate::parse::{positive, time};
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Id;

type Table = Map<String, Value>;
const INVALID: &str = "invalid_exchange";
const COVERAGE: &str = "wrong_coverage";

fn roster(v: &Value) -> Option<&Table> {
    v.as_object()
        .filter(|m| !m.is_empty() && m.keys().all(|k| Id::is_token(k)))
}

fn covers(v: &Value, expected: &Table) -> bool {
    v.as_object()
        .is_some_and(|m| m.len() == expected.len() && expected.keys().all(|k| m.contains_key(k)))
}

fn count(v: &Value) -> bool {
    v.as_u64().is_some_and(|n| u32::try_from(n).is_ok())
}

fn input(v: &Value) -> bool {
    fields(v, &["context", "batch"]) && refs(v, &["context", "batch"])
}

fn route(v: &Value, subjects: &Table, prior: Option<&Table>) -> bool {
    let from = &v["from"];
    fields(v, &["from", "links"])
        && match prior {
            None => from.is_null(),
            Some(groups) => from.as_str().is_some_and(|g| groups.contains_key(g)),
        }
        && covers(&v["links"], subjects)
        && subjects.keys().all(|s| {
            v["links"][s].as_array().is_some_and(|senders| {
                (prior.is_some() || senders.is_empty())
                    && senders.iter().all(|x| {
                        x.as_str()
                            .is_some_and(|k| k != s && subjects.contains_key(k))
                    })
                    && senders.windows(2).all(|p| p[0].as_str() < p[1].as_str())
            })
        })
}

fn schedule(plan: &Value) -> Option<&[Value]> {
    if !fields(plan, &["recipe", "candidates", "bytes", "cpu_ns", "rounds"])
        || !digest(&plan["recipe"])
        || !positive(&plan["candidates"])
        || !count(&plan["bytes"])
        || time(&plan["cpu_ns"]).is_none()
    {
        return None;
    }
    let rounds = plan["rounds"].as_array()?;
    let subjects = roster(&rounds.first()?["inputs"])?;
    let mut prior = None;
    for round in rounds {
        let groups = roster(&round["groups"])?;
        if !fields(round, &["inputs", "groups"])
            || !covers(&round["inputs"], subjects)
            || !round["inputs"].as_object()?.values().all(input)
            || !groups.values().all(|g| route(g, subjects, prior))
        {
            return None;
        }
        prior = Some(groups);
    }
    Some(rounds)
}

fn link(v: &Value, what: &str) -> bool {
    fields(v, &["run", what]) && refs(v, &["run", what])
}

fn step(v: &Value) -> bool {
    fields(
        v,
        &[
            "on",
            "input",
            "run",
            "state",
            "packet",
            "parent",
            "mail",
            "candidates",
            "bytes",
            "cpu_ns",
        ],
    ) && refs(v, &["on", "run", "state", "packet"])
        && input(&v["input"])
        && (v["parent"].is_null() || link(&v["parent"], "state"))
        && v["mail"]
            .as_object()
            .is_some_and(|m| m.iter().all(|(k, r)| Id::is_token(k) && link(r, "packet")))
        && count(&v["candidates"])
        && count(&v["bytes"])
        && (v["cpu_ns"].is_null() || time(&v["cpu_ns"]).is_some())
}

#[derive(Clone, Default)]
struct Totals<'a> {
    steps: usize,
    messages: usize,
    bytes: u64,
    cpu: u128,
    last: BTreeMap<&'a str, Option<usize>>,
}

impl<'a> Totals<'a> {
    fn account(
        &mut self,
        plan: &Value,
        round: usize,
        subject: &'a str,
        row: &Value,
        senders: &[Value],
        prior: Option<&Value>,
    ) -> Result<(), &'static str> {
        let parent = &row["parent"];
        let matches = match prior {
            None => parent.is_null(),
            Some(p) => parent["run"] == p[subject]["run"] && parent["state"] == p[subject]["state"],
        };
        if !matches {
            return Err("wrong_state");
        }
        let mail = row["mail"].as_object().ok_or(INVALID)?;
        if mail.len() != senders.len() {
            return Err("wrong_mail");
        }
        for sender in senders {
            let name = sender.as_str().ok_or(INVALID)?;
            let source = &prior.ok_or("wrong_mail")?[name];
            let got = mail.get(name).ok_or("wrong_mail")?;
            if got["run"] != source["run"] || got["packet"] != source["packet"] {
                return Err("wrong_mail");
            }
            self.bytes += source["bytes"].as_u64().ok_or(INVALID)?;
        }
        let cpu = time(&row["cpu_ns"]);
        if row["candidates"] != plan["candidates"]
            || row["bytes"].as_u64() > plan["bytes"].as_u64()
            || cpu > time(&plan["cpu_ns"])
        {
            return Err("wrong_budget");
        }
        self.cpu += u128::from(cpu.ok_or("missing_cost")?);
        self.messages += mail.len();
        self.steps += 1;
        let last = self.last.entry(subject).or_default();
        if !mail.is_empty() {
            *last = Some(round);
        }
        Ok(())
    }

    fn summary(&self) -> Value {
        json!({"steps":self.steps,"messages":self.messages,"bytes":self.bytes,
               "cpu_ns":self.cpu.to_string(),"last_delivery":self.last})
    }
}

fn evaluate(report: &Value, pin: &str) -> Result<Value, &'static str> {
    let plan = &report["plan"];
    let rounds = schedule(plan).ok_or(INVALID)?;
    let steps = report["steps"].as_array().ok_or(INVALID)?;
    if !fields(report, &["plan", "steps"]) {
        return Err(INVALID);
    }
    if id(plan) != pin {
        return Err("wrong_plan");
    }
    if rounds.len() != steps.len() {
        return Err(COVERAGE);
    }
    let mut runs = BTreeSet::new();
    let mut totals: BTreeMap<&str, Totals> = BTreeMap::new();
    for (i, (round, observed)) in rounds.iter().zip(steps).enumerate() {
        let groups = round["groups"].as_object().ok_or(INVALID)?;
        let inputs = round["inputs"].as_object().ok_or(INVALID)?;
        if !covers(observed, groups) || !groups.keys().all(|g| covers(&observed[g], inputs)) {
            return Err(COVERAGE);
        }
        let mut next = BTreeMap::new();
        for (group, path) in groups {
            let from = path["from"].as_str();
            let prior = from.map(|g| &steps[i - 1][g]);
            // A fork inherits all prior charges, including messages received
            // before disconnecting. Nothing from this round is a valid source.
            let mut cost = match from {
                Some(g) => totals.get(g).ok_or(INVALID)?.clone(),
                None => Totals::default(),
            };
            for (subject, batch) in inputs {
                let row = &observed[group][subject];
                if !step(row) {
                    return Err(INVALID);
                }
                let slot = json!({"plan":pin,"round":i+1,"group":group,"subject":subject});
                if row["on"] != id(&slot) || &row["input"] != batch {
                    return Err("wrong_input");
                }
                if !runs.insert(row["run"].as_str().ok_or(INVALID)?) {
                    return Err("reused_run");
                }
                let senders = path["links"][subject].as_array().ok_or(INVALID)?;
                cost.account(plan, i + 1, subject, row, senders, prior)?;
            }
            next.insert(group.as_str(), cost);
        }
        totals = next;
    }
    Ok(Value::Object(
        totals
            .into_iter()
            .map(|(k, t)| (k.to_owned(), t.summary()))
            .collect(),
    ))
}

/// Check complete paired practice histories against an independently supplied
/// plan digest. Use the strict wire parser and bound workload at the host.
pub fn review(report: &Value, expected_plan: &str) -> Value {
    match evaluate(report, expected_plan) {
        Ok(totals) => json!({"error":null,"totals":totals}),
        Err(error) => json!({"error":error,"totals":null}),
    }
}
