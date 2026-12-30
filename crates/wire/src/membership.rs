//! Membership 1. Serialized management-plane records for one trusted domain.
//! No network discovery, code loading, physical authority or thread creation.
mod host;
pub use host::{
    BoundUse, Candidate, GuardedWriter, Host, Lease, PortUse, PreparedUse, Refusal, SelectedPort,
    WriteAttempt, WriterError,
};

use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, parse, positive, time, token};
use serde_json::{Value, json};
use std::collections::{BTreeMap as Map, BTreeSet as Set};
use weftlark::Id;

pub const VERSION: &str = "1";

fn dictionary(v: &Value, predicate: fn(&Value) -> bool) -> bool {
    v.as_object()
        .is_some_and(|m| m.iter().all(|(k, v)| Id::is_token(k) && predicate(v)))
}

fn selection(v: &Value) -> bool {
    fields(
        v,
        &["scope", "job", "plan", "members", "claims", "until_ns"],
    ) && digest(&v["scope"])
        && token(&v["job"])
        && digest(&v["plan"])
        && time(&v["until_ns"]).is_some()
        && v["members"].as_object().is_some_and(|m| !m.is_empty())
        && dictionary(&v["members"], |m| {
            fields(m, &["incarnation", "manifest"])
                && positive(&m["incarnation"])
                && digest(&m["manifest"])
        })
        && v["claims"].as_array().is_some_and(|a| {
            a.iter().all(token) && a.windows(2).all(|w| w[0].as_str() < w[1].as_str())
        })
}

fn valid(e: &Value) -> bool {
    let Some(obj) = e.as_object() else {
        return false;
    };
    if !digest(&e["scope"]) || time(&e["at_ns"]).is_none() {
        return false;
    }
    let member = || token(&e["member"]) && positive(&e["incarnation"]);
    let job = || token(&e["job"]) && digest(&e["pin"]);
    let until = || time(&e["until_ns"]).is_some();
    match e["op"].as_str() {
        Some("tick") => obj.len() == 3,
        Some("join") => obj.len() == 7 && member() && until() && digest(&e["manifest"]),
        Some("renew") => obj.len() == 6 && member() && until(),
        Some("drain" | "leave") => obj.len() == 5 && member(),
        Some("bind") => obj.len() == 4 && selection(&e["selection"]),
        Some("check" | "retire") => obj.len() == 5 && job(),
        Some("release") => {
            obj.len() == 10
                && job()
                && until()
                && time(&e["sampled_ns"]).is_some()
                && grade(&e["clear"]).is_some()
                && dictionary(&e["members"], digest)
                && dictionary(&e["claims"], digest)
        }
        _ => false,
    }
}

#[derive(Debug)]
struct Member {
    incarnation: u32,
    manifest: String,
    until: u64,
    draining: bool,
    jobs: Set<String>,
}

#[derive(Debug)]
struct Job {
    pin: String,
    until: u64,
    members: Vec<String>,
    claims: Vec<String>,
    retired: Option<u64>,
}

/// Process even the retirements returned alongside a rejected operation.
#[derive(Debug)]
pub struct Change {
    pub code: &'static str,
    pub retired: Set<String>,
    pub until_ns: Option<u64>,
    departed: Vec<String>,
}

impl Change {
    pub fn record(&self) -> Value {
        json!({"code":self.code,"retired":self.retired,"until_ns":self.until_ns.map(|n|n.to_string())})
    }
}

/// A single-owner registry. Keep it and the physical resource account together.
/// Reconstruct unresolved claims and floors before accepting work after restart.
struct Directory {
    scope: Value,
    id: String,
    now: u64,
    floor: Map<String, u32>,
    online: Map<String, Member>,
    used: Set<String>,
    jobs: Map<String, Job>,
    held: Map<String, String>,
    // Sorted deadlines avoid a fleet scan on every heartbeat or final check.
    members_due: Set<(u64, String)>,
    jobs_due: Set<(u64, String)>,
}

impl Directory {
    fn new(scope: Value) -> Option<Self> {
        if !fields(
            &scope,
            &[
                "membership",
                "world",
                "run",
                "owner",
                "clock",
                "clock_epoch",
            ],
        ) || scope["membership"] != VERSION
            || !matches!(scope["world"].as_str(), Some("simulation" | "physical"))
            || !positive(&scope["clock_epoch"])
            || !["run", "owner", "clock"].iter().all(|k| token(&scope[k]))
        {
            return None;
        }
        Some(Self {
            id: hex(&manifest_id(&scope)),
            scope,
            now: 0,
            floor: Map::new(),
            online: Map::new(),
            used: Set::new(),
            jobs: Map::new(),
            held: Map::new(),
            members_due: Set::new(),
            jobs_due: Set::new(),
        })
    }

    fn retire(&mut self, job: &str, change: &mut Change) {
        let j = self.jobs.get_mut(job).unwrap();
        if j.retired.is_some() {
            return;
        }
        j.retired = Some(self.now);
        change.retired.insert(job.to_owned());
        self.jobs_due.remove(&(j.until, job.to_owned()));
        for name in &j.members {
            if let Some(m) = self.online.get_mut(name) {
                m.jobs.remove(job);
            }
        }
    }

    fn leave(&mut self, name: String, change: &mut Change) {
        let old = self.online.remove(&name).unwrap();
        self.members_due.remove(&(old.until, name.clone()));
        change.departed.push(name);
        for job in old.jobs {
            self.retire(&job, change);
        }
    }

    fn advance(&mut self, now: u64, change: &mut Change) {
        self.now = now;
        while let Some((_, name)) = self.members_due.first().filter(|(t, _)| *t <= now).cloned() {
            self.leave(name, change);
        }
        while let Some((_, job)) = self.jobs_due.first().filter(|(t, _)| *t <= now).cloned() {
            self.retire(&job, change);
        }
    }

    fn horizon(&self, j: &Job) -> u64 {
        j.members
            .iter()
            .fold(j.until, |t, k| t.min(self.online[k].until))
    }

    fn bind(&mut self, s: &Value, change: &mut Change) -> &'static str {
        let id = s["job"].as_str().unwrap();
        let until = time(&s["until_ns"]).unwrap();
        if s["scope"] != self.id {
            return "wrong_scope";
        }
        if self.used.contains(id) {
            return "reused";
        }
        if until <= self.now {
            return "expired";
        }
        let members = s["members"].as_object().unwrap();
        if !members.iter().all(|(name, r)| {
            self.online.get(name).is_some_and(|m| {
                !m.draining && r["incarnation"] == m.incarnation && r["manifest"] == m.manifest
            })
        }) {
            return "unavailable";
        }
        let claims: Vec<_> = s["claims"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap().to_owned())
            .collect();
        if claims.iter().any(|k| self.held.contains_key(k)) {
            return "busy";
        }
        let job = Job {
            pin: hex(&manifest_id(s)),
            until,
            members: members.keys().cloned().collect(),
            claims,
            retired: None,
        };
        for k in &job.members {
            self.online.get_mut(k).unwrap().jobs.insert(id.to_owned());
        }
        for k in &job.claims {
            self.held.insert(k.clone(), id.to_owned());
        }
        change.until_ns = Some(self.horizon(&job));
        self.jobs_due.insert((until, id.to_owned()));
        self.used.insert(id.to_owned());
        self.jobs.insert(id.to_owned(), job);
        "ok"
    }

    fn apply(&mut self, e: &Value, change: &mut Change) -> &'static str {
        if e["scope"] != self.id {
            return "wrong_scope";
        }
        let now = time(&e["at_ns"]).unwrap();
        if now < self.now {
            return "clock_regression";
        }
        self.advance(now, change);
        let op = e["op"].as_str().unwrap();
        if op == "tick" {
            return "ok";
        }
        if op == "bind" {
            return self.bind(&e["selection"], change);
        }
        if let Some(name) = e["member"].as_str() {
            let inc = e["incarnation"].as_u64().unwrap() as u32;
            if op == "join" {
                let until = time(&e["until_ns"]).unwrap();
                if self.floor.get(name).is_some_and(|n| inc <= *n) {
                    return "stale";
                }
                if self.online.contains_key(name) {
                    return "present";
                }
                if until <= now {
                    return "expired";
                }
                self.floor.insert(name.to_owned(), inc);
                self.members_due.insert((until, name.to_owned()));
                self.online.insert(
                    name.to_owned(),
                    Member {
                        incarnation: inc,
                        manifest: e["manifest"].as_str().unwrap().to_owned(),
                        until,
                        draining: false,
                        jobs: Set::new(),
                    },
                );
                return "ok";
            }
            let Some(m) = self.online.get_mut(name).filter(|m| m.incarnation == inc) else {
                return "stale";
            };
            match op {
                "drain" => m.draining = true,
                "renew" => {
                    let until = time(&e["until_ns"]).unwrap();
                    if m.draining {
                        return "draining";
                    }
                    if until <= m.until {
                        return "not_extended";
                    }
                    self.members_due.remove(&(m.until, name.to_owned()));
                    m.until = until;
                    self.members_due.insert((until, name.to_owned()));
                }
                _ => self.leave(name.to_owned(), change),
            }
            return "ok";
        }
        let id = e["job"].as_str().unwrap();
        let Some(j) = self.jobs.get(id).filter(|j| e["pin"] == j.pin) else {
            return "unrelated";
        };
        if op == "release" {
            let Some(at) = j.retired else { return "active" };
            let covers = |key: &str, list: &[String]| {
                let proofs = e[key].as_object().unwrap();
                proofs.len() == list.len() && list.iter().all(|k| proofs.contains_key(k))
            };
            if !(covers("members", &j.members) && covers("claims", &j.claims)) {
                return "incomplete";
            }
            let sampled = time(&e["sampled_ns"]).unwrap();
            if e["clear"] != "pass"
                || !(at < sampled && sampled <= now && now < time(&e["until_ns"]).unwrap())
            {
                return "unproved";
            }
            for k in &j.claims {
                self.held.remove(k);
            }
            self.jobs.remove(id);
        } else if j.retired.is_some() {
            return "retiring";
        } else if op == "check" {
            change.until_ns = Some(self.horizon(j));
        } else {
            self.retire(id, change);
        }
        "ok"
    }

    fn step(&mut self, e: &Value) -> Option<Change> {
        if !valid(e) {
            return None;
        }
        let mut out = Change {
            code: "ok",
            retired: Set::new(),
            until_ns: None,
            departed: Vec::new(),
        };
        out.code = self.apply(e, &mut out);
        Some(out)
    }

    fn summary(&self, results: Vec<Value>) -> Value {
        let ready: Map<_, _> = self
            .online
            .iter()
            .filter(|(_, m)| !m.draining)
            .map(|(name, m)| (name, m.incarnation))
            .collect();
        let jobs = |retired| {
            self.jobs
                .iter()
                .filter(|(_, j)| j.retired.is_some() == retired)
                .map(|(name, _)| name)
                .collect::<Vec<_>>()
        };
        json!({"error":null,"results":results,"available":ready,"active":jobs(false),
               "retiring":jobs(true),"held":self.held})
    }
}

/// Receive a complete, strictly decoded, independent domain history.
pub fn review(data: &Value) -> Option<Value> {
    if !fields(data, &["scope", "events"]) {
        return None;
    }
    let mut directory = Directory::new(data["scope"].clone())?;
    let events = data["events"].as_array()?.iter();
    if events.len() == 0 {
        return None;
    }
    let mut results = Vec::with_capacity(events.len());
    for event in events {
        results.push(directory.step(event)?.record());
    }
    Some(directory.summary(results))
}

pub fn reply(line: &mut [u8]) -> Value {
    parse(line).and_then(|v|review(&v)).unwrap_or_else(||
        json!({"error":"invalid_membership","available":null,"held":null,"active":null,"retiring":null,"results":null}))
}
