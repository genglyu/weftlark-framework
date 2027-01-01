//! Receiver-owned Robo Harness for the optional protocol/examples/learning/adaptation.md example.
//!
//! This runs outside the control loop. The host verifies the complete source,
//! mapping, evidence, current context and authorization before building a
//! snapshot. A worker sees only a detached task. No method grants execution,
//! interprets code, changes the selected version or manages an OS sandbox.
use crate::lock::{digest, fields, hash, hex, manifest_id};
use crate::{authoring, learning, parse};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use weftlark::residual::Band;
use weftlark::{Digest, Id, MAX_TIME};

const INVALID: &str = "invalid_assessment";

/// Most restrictive outstanding work wins. Even Compare needs independent tests.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Next {
    Compare,
    Fit,
    Observe,
    Review,
    Refuse,
}

fn band(values: &[Value]) -> Option<Band> {
    let [lo, hi] = values else { return None };
    let low = i32::try_from(lo.as_i64()?).ok()?;
    let high = i32::try_from(hi.as_i64()?).ok()?;
    (low <= high).then_some(Band { low, high })
}

fn covers(outer: Band, inner: Band) -> bool {
    outer.low <= inner.low && inner.high <= outer.high
}

fn compare(rule: &Value, fact: &Value) -> Option<Next> {
    let (kind, bounds) = rule.as_array()?.split_first()?;
    let kind = kind.as_str()?;
    let tested = band(bounds.get(..2)?)?;
    let fit = match (kind, bounds.len()) {
        ("capacity" | "domain", 2) => None,
        ("fit", 4) => Some(band(&bounds[2..]).filter(|&limit| covers(limit, tested))?),
        _ => return None,
    };
    if fact.is_null() {
        return Some(Next::Observe);
    }
    let current = band(fact.as_array()?)?;
    Some(match kind {
        "capacity" if covers(current, tested) => Next::Compare,
        "capacity" => Next::Refuse,
        _ if covers(tested, current) => Next::Compare,
        "domain" if current.low <= tested.high && tested.low <= current.high => Next::Observe,
        "fit" if fit.is_some_and(|limit| covers(limit, current)) => Next::Fit,
        _ => Next::Review,
    })
}

fn finding(value: &Value) -> Option<Next> {
    match value.as_str()? {
        "pass" | "skipped" => Some(Next::Compare),
        "fail" => Some(Next::Review),
        "unknown" => Some(Next::Observe),
        _ => None,
    }
}

/// Immutable account of the host's decision. Retain the original record by ID.
#[derive(Debug)]
pub struct Assessment {
    id: Digest,
    parent: Value,
    conditions: BTreeMap<String, Next>,
    rehearsal: Next,
    trial: Next,
}

impl Assessment {
    /// Supply the independently selected origin (e.g. Catalog Offer::id).
    /// Parse external bytes using the strict wire parser before this call.
    /// The host must verify the mapping and required key set independently.
    pub fn check(v: &Value, origin: Digest) -> Result<Self, &'static str> {
        let pins = [
            "origin", "parent", "context", "epoch", "mapping", "evidence",
        ];
        if !fields(
            v,
            &[
                "origin",
                "parent",
                "context",
                "epoch",
                "mapping",
                "evidence",
                "rules",
                "facts",
                "rehearsal",
                "trial",
            ],
        ) || !pins.iter().all(|k| digest(&v[*k]))
        {
            return Err(INVALID);
        }
        if v["origin"] != hex(&origin) {
            return Err("wrong_origin");
        }
        let rules = v["rules"].as_object().ok_or(INVALID)?;
        let facts = v["facts"].as_object().ok_or(INVALID)?;
        if rules.is_empty() || rules.len() != facts.len() {
            return Err(INVALID);
        }
        let mut conditions = BTreeMap::new();
        for (name, rule) in rules {
            if !Id::is_token(name) {
                return Err(INVALID);
            }
            let next = compare(rule, facts.get(name).ok_or(INVALID)?).ok_or(INVALID)?;
            conditions.insert(name.clone(), next);
        }
        Ok(Self {
            id: manifest_id(v),
            parent: v["parent"].clone(),
            conditions,
            rehearsal: finding(&v["rehearsal"]).ok_or(INVALID)?,
            trial: finding(&v["trial"]).ok_or(INVALID)?,
        })
    }

    pub fn id(&self) -> Digest {
        self.id
    }

    pub fn conditions(&self) -> &BTreeMap<String, Next> {
        &self.conditions
    }

    /// Work prompted by a rehearsal, independently of real observations.
    pub fn rehearsal(&self) -> Next {
        self.rehearsal
    }

    /// Work prompted by a trial, independently of a simulation's verdict.
    pub fn trial(&self) -> Next {
        self.trial
    }

    pub fn next(&self) -> Next {
        self.conditions
            .values()
            .copied()
            .fold(self.rehearsal.max(self.trial), Next::max)
    }

    /// Open one offline Authoring 1 job. A fitting algorithm may also be the
    /// worker. The receiver allocates a fresh nonce, binds the actual visible
    /// input inventory and separately decides whether to spend the budget.
    pub fn open(&self, task: Task<'_>) -> Result<Job, &'static str> {
        let purpose = match self.next() {
            Next::Review => "review",
            Next::Fit => "fit",
            _ => return Err("no_authoring_request"),
        };
        if !Id::is_token(task.nonce)
            || !Id::is_token(task.format)
            || !learning::learnable(task.part)
            || task.instructions.is_empty()
            || task.issued_ns >= task.until_ns
            || task.until_ns > MAX_TIME
        {
            return Err("invalid_task");
        }
        let brief = format!(
            "Weftlark {} {} {} {} {}\n\n{}",
            purpose,
            hex(&self.id),
            task.nonce,
            task.issued_ns,
            task.until_ns,
            task.instructions
        );
        let offer = json!({
            "authoring":"1", "parent":self.parent, "part":task.part, "format":task.format,
            "brief":hex(&hash(brief.as_bytes())), "inputs":hex(&task.inputs)
        });
        Ok(Job {
            assessment: self.id,
            offer,
            brief,
            issued_ns: task.issued_ns,
            until_ns: task.until_ns,
        })
    }
}

/// Times are on one receiver clock, in the epoch bound by the assessment.
pub struct Task<'a> {
    pub nonce: &'a str,
    pub issued_ns: u64,
    pub until_ns: u64,
    pub part: &'a str,
    pub format: &'a str,
    pub instructions: &'a str,
    pub inputs: Digest,
}

/// The receiver retains this value outside any worker. Drop it to cancel.
/// Neither Job nor Checked is cloneable. Persist revocations across restarts.
#[derive(Debug)]
pub struct Job {
    assessment: Digest,
    offer: Value,
    brief: String,
    issued_ns: u64,
    until_ns: u64,
}

impl Job {
    pub fn offer(&self) -> &Value {
        &self.offer
    }

    pub fn brief(&self) -> &str {
        &self.brief
    }

    /// Consume the job, parse the worker's proposal, and measure the actual
    /// inert bytes. Bound all data at ingress. Retain bytes by digest.
    pub fn inspect(self, proposal: &mut [u8], objects: &[&[u8]]) -> Result<Checked, &'static str> {
        let proposal = parse::parse(proposal).ok_or("invalid_authoring")?;
        let inventory: Vec<_> = objects.iter().map(|bytes| hex(&hash(bytes))).collect();
        let packet = json!({
            "offer":self.offer, "current":self.offer["parent"],
            "proposal":proposal, "inventory":inventory
        });
        let id = authoring::check(&packet)?;
        Ok(Checked { job: self, id })
    }
}

/// The final local check happens *after* parsing and hashing. The host
/// serializes it with invalidation. A retired attempt supplies None, even if
/// the same conditions have since returned.
#[derive(Debug)]
pub struct Checked {
    job: Job,
    id: Digest,
}

impl Checked {
    /// Return only an inert proposal ID for independent comparison.
    pub fn finish(self, current: Option<&Assessment>, now_ns: u64) -> Result<Digest, &'static str> {
        if current.map(Assessment::id) != Some(self.job.assessment) {
            return Err("obsolete_assessment");
        }
        if !(self.job.issued_ns..self.job.until_ns).contains(&now_ns) {
            return Err("outside_window");
        }
        Ok(self.id)
    }
}
