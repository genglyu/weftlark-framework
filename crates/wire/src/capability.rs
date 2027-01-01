//! Capability 1. Resolve an authenticated, host-collected snapshot before
//! Lock 1. No device probing, code loading, reservations or control authority.
mod catalog;
pub mod set;
mod validate;
use crate::lock::{hex, manifest_id};
use crate::parse::time;
pub use catalog::{AttachError, Catalog, Registration, Request};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
pub(crate) use validate::offer as valid_offer;
use weftlark::capability::{Guard, Live, Loss};
use weftlark::{Digest, MAX_TIME};

pub const VERSION: &str = "1";
type Reason = &'static str;

#[derive(Debug, PartialEq, Eq)]
pub enum Failure {
    Invalid,
    Unsupported,
    Exhausted,
    Unavailable(BTreeSet<Reason>),
    Ambiguous,
}

impl Failure {
    pub fn code(&self) -> Reason {
        match self {
            Self::Invalid => "invalid_capability",
            Self::Unsupported => "unsupported_capability",
            Self::Exhausted => "budget_exhausted",
            Self::Unavailable(_) => "unavailable",
            Self::Ambiguous => "ambiguous",
        }
    }
}

impl std::fmt::Display for Failure {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.code())
    }
}
impl std::error::Error for Failure {}

/// A validated choice. A plan names installed endpoints. Never execute `entry`
/// strings. Resolve each ID in the same trusted registry used at inspection.
#[derive(Debug)]
pub struct Plan {
    record: Value,
    id: Digest,
    at: u64,
    epoch: u32,
    wiring: Vec<BTreeMap<String, usize>>,
}

impl Plan {
    pub fn record(&self) -> &Value {
        &self.record
    }
    pub fn id(&self) -> Digest {
        self.id
    }

    /// After fresh resolution and a successful installation check, bind
    /// dependency monitoring to this specific Lock 1 receipt.
    pub fn watch(&self, binding: Digest) -> Result<Guard, Loss> {
        Guard::arm(
            Live {
                binding,
                plan: self.id,
                epoch: self.epoch,
            },
            self.at,
            time(&self.record["delay_ns"]).unwrap(),
            time(&self.record["until_ns"]).unwrap(),
        )
    }

    /// Construct passive endpoints from leaves up. No I/O or actuation in
    /// `connect`. Any error drops all partially constructed endpoints.
    pub fn assemble<T, E>(
        &self,
        mut connect: impl FnMut(&str, BTreeMap<&str, T>) -> Result<T, E>,
    ) -> Result<T, E> {
        self.assemble_indexed(|_, id, inputs| connect(id, inputs))
    }

    pub(crate) fn assemble_indexed<T, E>(
        &self,
        mut connect: impl FnMut(usize, &str, BTreeMap<&str, T>) -> Result<T, E>,
    ) -> Result<T, E> {
        let mut nodes: Vec<Option<T>> = (0..self.wiring.len()).map(|_| None).collect();
        for (i, inputs) in self.wiring.iter().enumerate().rev() {
            let args = inputs
                .iter()
                .map(|(slot, &child)| (slot.as_str(), nodes[child].take().unwrap()))
                .collect();
            let id = self.record["steps"][i]["provider"].as_str().unwrap();
            nodes[i] = Some(connect(i, id, args)?);
        }
        Ok(nodes[0].take().unwrap())
    }
}

fn covers(outer: &Value, inner: &Value) -> bool {
    inner.as_object().unwrap().iter().all(|(k, wanted)| {
        let have = &outer[k];
        have[0] == wanted[0]
            && have[1].as_i64() <= wanted[1].as_i64()
            && wanted[2].as_i64() <= have[2].as_i64()
    })
}

fn names(v: &Value) -> impl Iterator<Item = &str> {
    v.as_array().unwrap().iter().map(|v| v.as_str().unwrap())
}

fn port(v: &Value) -> [&str; 8] {
    validate::PORT.map(|key| v["port"][key].as_str().unwrap())
}

struct Provider<'a> {
    id: &'a str,
    offer: &'a Value,
    proof: &'a Value,
    rejected: Option<Reason>,
}

impl<'a> Provider<'a> {
    fn inspect(id: &'a str, offer: &'a Value, proof: &'a Value, scope: &str, at: u64) -> Self {
        let rejected = if proof["status"] != "pass" {
            Some("unchecked")
        } else if proof["offer"] != hex(&manifest_id(&json!({"id":id,"offer":offer}))) {
            Some("changed")
        } else if proof["scope"] != scope {
            Some("wrong_scope")
        } else if proof["selection"] != offer["selection"] {
            Some("unselected")
        } else if at < time(&proof["from_ns"]).unwrap() || at >= time(&proof["until_ns"]).unwrap() {
            Some("expired")
        } else if !covers(&offer["rated"], &proof["available"]) {
            Some("limits")
        } else {
            None
        };
        Self {
            id,
            offer,
            proof,
            rejected,
        }
    }
}

// A slot points to the next sibling (or its uncle). Its parent is an
// occurrence in the current preorder, not a global visited flag.
#[derive(Clone, Copy)]
struct Slot<'a> {
    need: &'a Value,
    name: &'a str,
    parent: Option<usize>,
    next: Option<usize>,
    period: u64,
    deadline: u64,
}

#[derive(Clone, Copy)]
struct Totals {
    delay: u64,
    until: u64,
}

#[derive(Clone, Copy)]
struct Choice<'a> {
    source: &'a Provider<'a>,
    slot: usize,
    resume: usize,
    previous_len: usize,
    before: Totals,
}

struct Search<'a> {
    now: u64,
    slots: Vec<Slot<'a>>,
    path: Vec<Choice<'a>>,
    used: BTreeSet<&'a str>,
    totals: Totals,
}

impl<'a> Search<'a> {
    fn enter(
        &mut self,
        index: usize,
        source: &'a Provider<'a>,
        resume: usize,
    ) -> Result<Option<usize>, Reason> {
        let slot = self.slots[index];
        let mut ancestor = slot.parent;
        while let Some(i) = ancestor {
            let choice = self.path[i];
            if choice.source.id == source.id {
                return Err("cycle");
            }
            ancestor = self.slots[choice.slot].parent;
        }
        if let Some(reason) = source.rejected {
            return Err(reason);
        }
        if !covers(&source.proof["available"], &slot.need["limits"]) {
            return Err("limits");
        }
        let offer = source.offer;
        if names(&offer["resources"]).any(|r| self.used.contains(r)) {
            return Err("busy");
        }
        let period = slot.period.min(time(&slot.need["period_ns"]).unwrap());
        if time(&offer["period_ns"]).unwrap() > period {
            return Err("period");
        }

        // Every summand is at most i64::MAX and we never accumulate past
        // the root budget. Use the subtree start so siblings share only
        // their ancestors' budget, never each other's local deadlines.
        let before = self.totals;
        let deadline = slot
            .deadline
            .min(before.delay + time(&slot.need["within_ns"]).unwrap());
        let delay = before.delay + time(&offer["delay_ns"]).unwrap();
        if delay > deadline {
            return Err("delay");
        }
        let until = before.until.min(time(&source.proof["until_ns"]).unwrap());
        if self.now + delay >= until {
            return Err("expired");
        }

        let parent = Some(self.path.len());
        self.path.push(Choice {
            source,
            slot: index,
            resume,
            previous_len: self.slots.len(),
            before,
        });
        self.totals = Totals { delay, until };
        self.used.extend(names(&offer["resources"]));
        let mut next = slot.next;
        // serde_json::Map is sorted by default. Explicit ordering also
        // works when a downstream crate enables preserve_order.
        let mut inputs: Vec<_> = offer["requires"].as_object().unwrap().iter().collect();
        inputs.sort_unstable_by_key(|(name, _)| *name);
        for (name, need) in inputs.into_iter().rev() {
            self.slots.push(Slot {
                need,
                name,
                parent,
                next,
                period,
                deadline,
            });
            next = Some(self.slots.len() - 1);
        }
        Ok(next)
    }

    fn undo(&mut self) -> Option<(usize, usize)> {
        let last = self.path.pop()?;
        self.totals = last.before;
        self.slots.truncate(last.previous_len);
        for r in names(&last.source.offer["resources"]) {
            self.used.remove(r);
        }
        Some((last.slot, last.resume))
    }

    fn plan(&self, scope: &str, goal: &Value, epoch: u32) -> Plan {
        let mut wiring = vec![BTreeMap::new(); self.path.len()];
        let mut steps = Vec::with_capacity(self.path.len());
        for (i, choice) in self.path.iter().enumerate() {
            let slot = self.slots[choice.slot];
            if let Some(parent) = slot.parent {
                wiring[parent].insert(slot.name.to_owned(), i);
            }
            let p = choice.source;
            steps.push(json!({"provider":p.id,"offer":p.proof["offer"],"proof":hex(&manifest_id(p.proof))}));
        }
        let record = json!({"capability": VERSION, "scope":scope, "goal":hex(&manifest_id(goal)),
            "steps":steps,"delay_ns":self.totals.delay.to_string(),"until_ns":self.totals.until.to_string()});
        Plan {
            id: manifest_id(&record),
            at: self.now,
            epoch,
            record,
            wiring,
        }
    }
}

/// Deterministic bounded DFS over a flat catalog. A disqualified or cyclic
/// branch is local. Exhaustion invalidates every tentative answer.
pub fn resolve(input: &Value) -> Result<Plan, Failure> {
    validate::snapshot(input)?;
    let scope = hex(&manifest_id(&input["scope"]));
    let now = time(&input["at_ns"]).unwrap();
    let goal = &input["goal"];
    let mut catalog = BTreeMap::<_, Vec<_>>::new();
    for (id, offer) in input["offers"].as_object().unwrap() {
        let p = Provider::inspect(id, offer, &input["checks"][id], &scope, now);
        catalog.entry(port(offer)).or_default().push(p);
    }
    for list in catalog.values_mut() {
        list.sort_unstable_by_key(|p| p.id);
    }
    let mut search = Search {
        now,
        slots: vec![Slot {
            need: goal,
            name: "",
            parent: None,
            next: None,
            period: MAX_TIME,
            deadline: MAX_TIME,
        }],
        path: Vec::new(),
        used: names(&input["busy"]).collect(),
        totals: Totals {
            delay: 0,
            until: MAX_TIME,
        },
    };
    let mut budget = input["budget"].as_u64().unwrap();
    let mut reasons = BTreeSet::new();
    let mut best = None;
    let mut fastest = MAX_TIME;
    let mut tied = false;
    let mut current = Some(0usize);
    let mut start = 0;
    'visit: loop {
        if let Some(index) = current {
            let need = search.slots[index].need;
            let mut found = start != 0;
            if let Some(list) = catalog.get(&port(need)) {
                for (i, p) in list.iter().enumerate().skip(start) {
                    if !names(&need["kinds"]).any(|k| p.offer["kind"] == k) {
                        continue;
                    }
                    found = true;
                    budget = budget.checked_sub(1).ok_or(Failure::Exhausted)?;
                    match search.enter(index, p, i + 1) {
                        Ok(next) => {
                            current = next;
                            start = 0;
                            continue 'visit;
                        }
                        Err(e) => {
                            reasons.insert(e);
                        }
                    }
                }
            }
            if !found {
                reasons.insert("missing");
            }
        } else if search.totals.delay < fastest {
            fastest = search.totals.delay;
            best = Some(search.plan(
                &scope,
                goal,
                input["scope"]["epoch"].as_u64().unwrap() as u32,
            ));
            tied = false;
        } else if search.totals.delay == fastest {
            tied = true;
        }
        let Some((prior, resume)) = search.undo() else {
            break;
        };
        current = Some(prior);
        start = resume;
    }
    if tied {
        return Err(Failure::Ambiguous);
    }
    best.ok_or(Failure::Unavailable(reasons))
}

/// One JSON Lines response. The parser rejects duplicate keys at any depth.
pub fn reply(bytes: &mut [u8]) -> Value {
    answer(
        crate::parse::parse(bytes)
            .as_ref()
            .ok_or(Failure::Invalid)
            .and_then(resolve),
    )
}

fn answer(result: Result<Plan, Failure>) -> Value {
    match result {
        Ok(plan) => json!({"error":null,"reasons":[],"plan":plan.record,"plan_id":hex(&plan.id)}),
        Err(e) => {
            let reasons = match &e {
                Failure::Unavailable(r) => json!(r),
                _ => json!([]),
            };
            json!({"error":e.code(),"reasons":reasons,"plan":null,"plan_id":null})
        }
    }
}
