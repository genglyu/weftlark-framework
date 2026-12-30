//! Offline multi-port inquiries. Scheduling, evidence, and resource
//! accounting are distinct. No device I/O, authorization or implied exit.
mod evidence;
mod plan;
mod series;
mod station;

use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, grade_name, parse, token};
use plan::Plan;
use serde_json::{Value, json};
pub use series::{review_series, review_series_with_origins};
pub use station::{review_station, review_station_with_origins};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Digest;
use weftlark::Grade::{self, Pass};
use weftlark::inquiry::allocate;

type Ids = BTreeSet<String>;
type Table = serde_json::Map<String, Value>;

fn id(value: &Value) -> String {
    hex(&manifest_id(value))
}

fn roles(v: &Value) -> Option<BTreeSet<&str>> {
    let mut result = BTreeSet::new();
    for item in v.as_array()? {
        let name = item.as_str()?;
        if !token(item) || result.last().is_some_and(|p| *p >= name) {
            return None;
        }
        result.insert(name);
    }
    Some(result)
}

fn proof(v: &Value) -> bool {
    v.is_null() || digest(v)
}

// Even an incorrect ticket identifies a binding, never an independent
// proof. Reserve a whole phase before checking any competing evidence.
fn reserve(used: &mut Ids, record: &Value) {
    used.insert(id(record));
    for key in ["ticket", "pin", "occupancy"] {
        if let Some(value) = record[key].as_str() {
            used.insert(value.to_owned());
        }
    }
}

// A duplicate in one phase disqualifies *every* claimant in that phase,
// even the first key visited. Keep submitted IDs across later slots.
fn collisions<'a>(used: &mut Ids, values: impl Iterator<Item = &'a str>) -> BTreeSet<&'a str> {
    values.filter(|s| !used.insert((*s).to_owned())).collect()
}

struct Round<'a> {
    retired: BTreeSet<&'a str>,
    held: Table,
    results: Table,
    partial: usize,
}

impl<'a> Round<'a> {
    fn slot(
        &mut self,
        p: &Plan<'a>,
        number: usize,
        slot: &Value,
        used: &mut Ids,
        origins: &impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
    ) -> Option<Value> {
        if !fields(slot, &["acks", "answers", "returns"]) {
            return None;
        }
        let mut ready = BTreeSet::new();
        let acknowledgements = slot["acks"].as_object()?;
        for (owner, ack) in acknowledgements {
            if !digest(ack) || !p.ports.contains_key(owner) {
                return None;
            }
            used.insert(ack.as_str()?.to_owned());
        }
        // The same owner may return with a different generation. The
        // same binding may also be advertised under a different name.
        let occupied: BTreeSet<_> = self
            .held
            .values()
            .filter_map(|v| v["pin"].as_str())
            .collect();
        for (owner, pin) in p.ports {
            let expected = id(&json!({"plan":p.key, "slot":number, "owner":owner}));
            if acknowledgements
                .get(owner)
                .is_some_and(|ack| *ack == expected)
                && !self.held.contains_key(owner)
                && !occupied.contains(pin.as_str()?)
            {
                ready.insert(owner.as_str());
            }
            used.insert(expected);
        }

        // Neither the replies nor future releases enter this election.
        let pending = p
            .demands
            .iter()
            .filter(|d| !self.retired.contains(d.question));
        let vote = allocate(p.policy, pending, &ready)?;
        used.insert(id(&slot["acks"]));
        let mut started = BTreeMap::new();
        for name in vote.started {
            let ticket = id(&json!({"plan":p.key, "slot":number, "question":name}));
            for owner in p.questions[name]["needs"].as_object()?.keys() {
                let claim = json!({"ticket":ticket, "pin":p.ports[owner]});
                used.insert(id(&claim));
                self.held.insert(owner.clone(), claim);
            }
            used.insert(ticket.clone());
            started.insert(name, ticket);
            self.retired.insert(name);
        }
        self.partial += vote.partial.len();

        let answers = slot["answers"].as_object()?;
        if answers.keys().any(|k| !started.contains_key(k.as_str())) {
            return None;
        }
        let claims = evidence::Claims::collect(answers, used, origins)?;
        for (name, ticket) in &started {
            let (seen, unique) = match answers.get(*name) {
                None => (Grade::Unknown, Grade::Unknown),
                Some(report) => claims.evaluate(&p.questions[*name], ticket, report)?,
            };
            self.results.insert(
                (*name).to_owned(),
                json!({
                    "slot":number, "seen":grade_name(seen), "unique":grade_name(unique)
                }),
            );
        }
        used.insert(id(&slot["answers"]));
        let released = self.release(p, slot["returns"].as_object()?, used)?;
        used.insert(id(&slot["returns"]));
        used.insert(id(slot));
        Some(
            json!({"votes":vote.votes,"partial":vote.partial,"started":started,
                    "released":released,"held":self.held}),
        )
    }

    fn release(&mut self, p: &Plan, returns: &Table, used: &mut Ids) -> Option<Ids> {
        for x in returns.values() {
            reserve(used, x);
        }
        let duplicates = collisions(used, returns.values().filter_map(|x| x["proof"].as_str()));
        let mut released = Ids::new();
        for (owner, x) in returns {
            if (!p.ports.contains_key(owner) && !p.initial.contains_key(owner))
                || !fields(x, &["ticket", "pin", "state", "proof"])
                || !digest(&x["ticket"])
                || !digest(&x["pin"])
                || !proof(&x["proof"])
            {
                return None;
            }
            if grade(&x["state"])? == Pass
                && x["proof"].as_str().is_some_and(|k| !duplicates.contains(k))
                && let Some(claim) = self.held.get(owner)
                && claim["ticket"] == x["ticket"]
                && claim["pin"] == x["pin"]
            {
                self.held.remove(owner);
                released.insert(owner.clone());
            }
        }
        Some(released)
    }

    fn summarize(&mut self, p: &Plan) -> Value {
        let mut misses = BTreeMap::new();
        let mut max_wait = None;
        let mut seen = 0;
        let mut unique = 0;
        for d in &p.demands {
            let count = misses.entry(d.member).or_insert(0usize);
            if let Some(r) = self.results.get(d.question) {
                if let Some(s) = r["slot"].as_u64() {
                    max_wait = max_wait.max(Some(s - 1));
                }
                seen += usize::from(r["seen"] == "pass");
                unique += usize::from(r["unique"] == "pass");
            } else {
                *count += 1;
                self.results.insert(
                    d.question.to_owned(),
                    json!({"slot":null,"seen":"unknown","unique":"unknown"}),
                );
            }
        }
        json!({"requests":p.demands.len(),"started":self.retired.len(),"seen":seen,
               "unique":unique,"partial":self.partial,"max_wait":max_wait,"misses":misses})
    }
}

fn batch(
    data: &Value,
    used: &mut Ids,
    origins: &impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
) -> Option<Value> {
    if !fields(data, &["plan", "slots"]) {
        return None;
    }
    let p = Plan::read(&data["plan"], used)?;
    let mut state = Round {
        retired: BTreeSet::new(),
        held: p.initial.clone(),
        results: Table::new(),
        partial: 0,
    };
    let slots = data["slots"].as_array()?;
    if slots.is_empty() {
        return None;
    }
    let mut log = Vec::with_capacity(slots.len());
    for (i, slot) in slots.iter().enumerate() {
        log.push(state.slot(&p, i + 1, slot, used, origins)?);
    }
    // Only *subsequent* submissions can reference a complete archive.
    used.insert(id(&data["slots"]));
    used.insert(id(data));
    let metrics = state.summarize(&p);
    Some(json!({"error":null,"plan":p.key,"slots":log,"questions":state.results,"metrics":metrics}))
}

/// Inspect a single, independent batch. For a continuous sequence with
/// outstanding claims and cross-batch accounting, use [`review_series`].
pub fn review(data: &Value) -> Option<Value> {
    review_with_origins(data, |key| Some(BTreeSet::from([*key])))
}

/// Resolve each fragment's `raw` against a trusted, frozen local index.
/// Return all original acquisition IDs or `None` on incomplete provenance.
/// An empty set cannot prove independence. The default [`review`] assumes
/// the supplied IDs already name canonical original captures.
pub fn review_with_origins(
    data: &Value,
    origins: impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
) -> Option<Value> {
    batch(data, &mut Ids::new(), &origins)
}

/// Strict one-line entry for a batch.
pub fn reply(bytes: &mut [u8]) -> Value {
    parse(bytes)
        .and_then(|v| review(&v))
        .unwrap_or_else(invalid)
}

/// Strict one-line entry for a nonempty array of consecutive batches.
pub fn reply_series(bytes: &mut [u8]) -> Value {
    parse(bytes)
        .and_then(|v| review_series(&v))
        .unwrap_or_else(invalid)
}

/// Strict one-line entry for a question and optional station history.
pub fn reply_station(bytes: &mut [u8]) -> Value {
    parse(bytes)
        .and_then(|v| review_station(&v))
        .unwrap_or_else(invalid)
}

fn invalid() -> Value {
    json!({"error":"invalid_inquiry"})
}
