//! Validate the frozen plan before observing any replies.
use super::{Ids, Table, id, roles};
use crate::lock::{digest, fields};
use crate::parse::{positive, time, token};
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::Id;
use weftlark::inquiry::{Demand, Policy};

pub(super) struct Plan<'a> {
    pub key: String,
    pub policy: Policy,
    pub demands: Vec<Demand<&'a str>>,
    pub questions: &'a Table,
    pub ports: &'a Table,
    pub initial: &'a Table,
}

fn demand<'a>(key: &'a str, q: &'a Value, ports: &Table) -> Option<Demand<&'a str>> {
    if !Id::is_token(key)
        || !fields(
            q,
            &[
                "member",
                "order",
                "station",
                "target",
                "occupancy",
                "keeper",
                "verifier",
                "accepted_ns",
                "ready_by_ns",
                "until_ns",
                "ttl_ns",
                "needs",
            ],
        )
        || !["member", "order", "station", "target", "keeper", "verifier"]
            .iter()
            .all(|k| token(&q[*k]))
        || !digest(&q["occupancy"])
        || q["keeper"] == q["verifier"]
        || time(&q["accepted_ns"])? > time(&q["ready_by_ns"])?
        || time(&q["ready_by_ns"])? >= time(&q["until_ns"])?
        || time(&q["ttl_ns"])? == 0
    {
        return None;
    }
    let mut actors = BTreeSet::from([q["keeper"].as_str()?, q["verifier"].as_str()?]);
    let needs = q["needs"].as_object()?;
    if needs.is_empty() {
        return None;
    }
    for (owner, need) in needs {
        if !ports.contains_key(owner)
            || !fields(need, &["source", "roles"])
            || !token(&need["source"])
            || !actors.insert(need["source"].as_str()?)
            || roles(&need["roles"])?.is_empty()
        {
            return None;
        }
    }
    Some(Demand {
        question: key,
        member: q["member"].as_str()?,
        ports: needs.keys().map(String::as_str).collect(),
    })
}

impl<'a> Plan<'a> {
    pub fn read(p: &'a Value, reserved: &mut Ids) -> Option<Self> {
        if !fields(
            p,
            &[
                "world",
                "run",
                "clock",
                "clock_epoch",
                "batch",
                "policy",
                "priority",
                "ports",
                "questions",
                "held",
            ],
        ) || !matches!(p["world"].as_str(), Some("simulation" | "physical"))
            || !token(&p["run"])
            || !token(&p["clock"])
            || !positive(&p["clock_epoch"])
            || !positive(&p["batch"])
        {
            return None;
        }
        let policy = match p["policy"].as_str()? {
            "common" => Policy::Common,
            "local" => Policy::LocalFirst,
            _ => return None,
        };
        let ports = p["ports"].as_object()?;
        let mut selected = BTreeSet::new();
        for (owner, pin) in ports {
            if !Id::is_token(owner) || !digest(pin) || !selected.insert(pin.as_str()?) {
                return None;
            }
            reserved.insert(pin.as_str()?.to_owned());
        }
        let initial = p["held"].as_object()?;
        for (owner, claim) in initial {
            // A departed owner may still owe an exit. It need not be
            // selected or even present in the current catalog.
            if !Id::is_token(owner)
                || !fields(claim, &["ticket", "pin"])
                || !digest(&claim["pin"])
                || !digest(&claim["ticket"])
            {
                return None;
            }
            super::reserve(reserved, claim);
        }
        let questions = p["questions"].as_object()?;
        let priority = p["priority"].as_array()?;
        if priority.len() != questions.len() {
            return None;
        }
        let mut order = BTreeSet::new();
        let mut demands = Vec::with_capacity(priority.len());
        for entry in priority {
            let name = entry.as_str()?;
            if !order.insert(name) {
                return None;
            }
            let q = questions.get(name)?;
            demands.push(demand(name, q, ports)?);
            reserved.insert(q["occupancy"].as_str()?.to_owned());
            reserved.insert(id(q));
        }
        let key = id(p);
        reserved.insert(key.clone());
        Some(Self {
            key,
            policy,
            demands,
            questions,
            ports,
            initial,
        })
    }
}
