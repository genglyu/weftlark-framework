//! Read-only review of a request to restore the requester's own view.
//! These records do not issue a movement order or certify a clear route.
mod origins;
mod view;
pub use origins::{Origin, reply_origins, review_with_origins};
pub use view::{reply_view, review_view};

use crate::lock::{fields, manifest_id};
use crate::parse::{grade, grade_name, parse, positive, time, token};
use crate::usage::hash;
use serde_json::{Value, json};
use std::collections::BTreeSet;
use weftlark::Grade::{self, Fail, Pass, Unknown};
use weftlark::visibility::{Order, Passage};
use weftlark::{Digest, Id};

fn scope(v: &Value) -> bool {
    matches!(v["world"].as_str(), Some("simulation" | "physical"))
        && token(&v["run"])
        && token(&v["clock"])
        && positive(&v["clock_epoch"])
}

fn valid(ok: bool) -> Grade {
    if ok { Pass } else { Fail }
}

type Resolve<'a> = dyn Fn(&Digest, Option<&Value>) -> Grade + 'a;

struct History<'a> {
    request: &'a Value,
    key: Digest,
    until: u64,
    needs: BTreeSet<&'a str>,
    identities: BTreeSet<Digest>,
    latest: u64,
    resolve: &'a Resolve<'a>,
}

impl<'a> History<'a> {
    fn open(q: &'a Value, resolve: &'a Resolve<'a>) -> Option<Self> {
        if !fields(
            q,
            &[
                "world",
                "run",
                "job",
                "clock",
                "clock_epoch",
                "requester",
                "route",
                "verifier",
                "loss",
                "opened_ns",
                "until_ns",
                "helpers",
                "needs",
            ],
        ) || !scope(q)
            || !["job", "route", "requester", "verifier"]
                .iter()
                .all(|k| token(&q[*k]))
            || q["requester"] == q["verifier"]
        {
            return None;
        }
        let latest = time(&q["opened_ns"])?;
        let until = time(&q["until_ns"])?;
        let helpers = q["helpers"].as_object()?;
        let key = manifest_id(q);
        let mut identities = BTreeSet::from([key, hash(&q["loss"])?]);
        for (helper, pin) in helpers {
            if !Id::is_token(helper)
                || q["requester"] == helper.as_str()
                || q["verifier"] == helper.as_str()
                || !identities.insert(hash(pin)?)
            {
                return None;
            }
        }
        let mut needs = BTreeSet::new();
        for entry in q["needs"].as_array()? {
            if !token(entry) || !needs.insert(entry.as_str()?) {
                return None;
            }
        }
        if helpers.is_empty() || needs.is_empty() || latest >= until {
            return None;
        }
        Some(Self {
            request: q,
            key,
            until,
            needs,
            identities,
            latest,
            resolve,
        })
    }

    // A broken link remains attached to the event. A newly computed digest
    // for a descendant can never restore an unproved ancestor.
    fn link(&mut self, event: &Value, parent: Digest) -> Option<Grade> {
        let at = time(&event["at_ns"])?;
        let on = hash(&event["on"])?;
        let result = valid(at >= self.latest && on == parent);
        self.latest = self.latest.max(at);
        self.identities.insert(on);
        if let Some(pin) = event.get("pin") {
            // Even a wrong binding cannot serve as later independent evidence.
            self.identities.insert(hash(pin)?);
        }
        Some(result)
    }

    fn fresh(&mut self, proof: &Value, fact: Option<&Value>) -> Option<Grade> {
        if proof.is_null() {
            return Some(Unknown);
        }
        let id = hash(proof)?;
        if !self.identities.insert(id) {
            return Some(Fail);
        }
        Some((self.resolve)(&id, fact))
    }

    fn proof(&mut self, event: &Value, fact: Option<&Value>) -> Option<Grade> {
        let result = self.fresh(&event["proof"], fact)?;
        self.identities.insert(manifest_id(event));
        Some(result)
    }

    fn offer(
        &mut self,
        event: &Value,
        parent: Digest,
        until: u64,
        pin: Option<Digest>,
    ) -> Option<Grade> {
        if event.is_null() {
            return Some(Unknown);
        }
        let keys = ["on", "at_ns", "until_ns", "proof", "state", "pin"];
        if !fields(event, if pin.is_some() { &keys } else { &keys[..5] }) {
            return None;
        }
        let end = time(&event["until_ns"])?;
        if time(&event["at_ns"])? >= end {
            return None;
        }
        let mut result = self.link(event, parent)?.and(valid(end <= until));
        if let Some(id) = pin {
            result = result.and(valid(hash(&event["pin"])? == id));
        }
        Some(
            result
                .and(grade(&event["state"])?)
                .and(self.proof(event, pin.map(|_| event))?),
        )
    }

    fn attempt(&mut self, a: &Value, pin: Digest) -> Option<(Value, Option<Order>)> {
        let (f, s, o) = (&a["fact"], &a["suggestion"], &a["order"]);
        if (f.is_null() && !s.is_null()) || (s.is_null() && !o.is_null()) {
            return None;
        }
        let fact = self.offer(f, self.key, self.until, Some(pin))?;
        let suggestion = if s.is_null() {
            Unknown
        } else {
            fact.and(self.offer(s, manifest_id(f), time(&f["until_ns"])?, None)?)
        };
        let outcome = if o.is_null() {
            None
        } else {
            if !fields(o, &["on", "at_ns", "pin", "proof", "status"]) {
                return None;
            }
            let status = match o["status"].as_str()? {
                "declined" => Order::Declined,
                "claimed" => Order::Claimed,
                "unknown" => Order::Unknown,
                _ => return None,
            };
            let checked = suggestion
                .and(self.link(o, manifest_id(s))?)
                .and(valid(hash(&o["pin"])? == pin))
                .and(valid(time(&o["at_ns"])? < time(&s["until_ns"])?))
                .and(self.proof(o, None)?);
            Some(if checked == Pass {
                status
            } else {
                Order::Unknown
            })
        };
        let label = match outcome {
            None => "none",
            Some(Order::Declined) => "declined",
            Some(Order::Claimed) => "claimed",
            Some(Order::Unknown) => "unknown",
        };
        Some((
            json!({"fact":grade_name(fact),"suggestion":grade_name(suggestion),"order":label}),
            outcome,
        ))
    }

    // Stop and exit may legitimately arrive after the request expired.
    fn witness(&mut self, event: &Value, parent: Digest, prior: Grade) -> Option<Grade> {
        if !fields(event, &["source", "on", "at_ns", "proof", "state"]) || !token(&event["source"])
        {
            return None;
        }
        Some(
            prior
                .and(self.link(event, parent)?)
                .and(valid(event["source"] == self.request["verifier"]))
                .and(grade(&event["state"])?)
                .and(self.proof(event, None)?),
        )
    }

    fn local(&mut self, r: &Value, exit: &Value, released: Grade) -> Option<(Grade, Grade)> {
        if r.is_null() {
            return Some((Unknown, Unknown));
        }
        if !fields(
            r,
            &["source", "on", "at_ns", "state", "proof", "observations"],
        ) || !token(&r["source"])
        {
            return None;
        }
        let after = time(&exit["at_ns"])?;
        let at = time(&r["at_ns"])?;
        let mut own = released.and(self.link(r, manifest_id(exit))?).and(valid(
            at < self.until && r["source"] == self.request["requester"],
        ));
        let observations = r["observations"].as_object()?;
        for (name, item) in observations {
            if !self.needs.contains(name.as_str())
                || !fields(item, &["raw", "lower_ns", "upper_ns", "state"])
            {
                return None;
            }
            let lower = time(&item["lower_ns"])?;
            let upper = time(&item["upper_ns"])?;
            if lower > upper {
                return None;
            }
            own = own
                .and(valid(after < lower && upper <= at))
                .and(grade(&item["state"])?)
                .and(self.fresh(&item["raw"], None)?);
        }
        if observations.len() < self.needs.len() {
            own = own.and(Unknown);
        }
        let recovered = own.and(grade(&r["state"])?).and(self.proof(r, None)?);
        Some((own, recovered))
    }
}

/// Review a strict history or a prefix, including every possible claim.
/// Invalid records cannot retire an existing claim. The route owner must
/// retain the preceding history and reconcile conflicting accounts.
/// Checks declared identities only. Use [`review_with_origins`] to check
/// external archives for matching copies under a different name.
pub fn review(input: &Value) -> Option<Value> {
    review_checked(input, &|_, _| Pass)
}

fn review_checked(input: &Value, resolve: &Resolve<'_>) -> Option<Value> {
    if !fields(input, &["request", "attempts", "stop", "exit", "recheck"]) {
        return None;
    }
    let q = &input["request"];
    let mut history = History::open(q, resolve)?;
    let mut seen = BTreeSet::new();
    let mut attempts = Vec::new();
    let mut route = Passage::new();
    let mut holder = None;
    for a in input["attempts"].as_array()? {
        let helper = a["helper"].as_str()?;
        if !route.may_ask_next()
            || !fields(a, &["helper", "fact", "suggestion", "order"])
            || !seen.insert(helper)
        {
            return None;
        }
        let pin = hash(q["helpers"].get(helper)?)?;
        let (report, outcome) = history.attempt(a, pin)?;
        attempts.push(report);
        if let Some(order) = outcome {
            let id = manifest_id(&a["order"]);
            if !route.record(id, order) {
                return None;
            }
            if route.held() {
                holder = Some((
                    helper,
                    id,
                    if order == Order::Claimed {
                        Pass
                    } else {
                        Unknown
                    },
                ));
            }
        }
    }
    let (stop, exit, recheck) = (&input["stop"], &input["exit"], &input["recheck"]);
    let mut stopped = Unknown;
    let mut released = Unknown;
    if !stop.is_null() {
        let (_, id, prior) = holder?;
        stopped = history.witness(stop, id, prior)?;
        if stopped == Pass && !route.stop(id, manifest_id(stop), stopped) {
            return None;
        }
    }
    if !exit.is_null() {
        if stop.is_null() {
            return None;
        }
        released = history.witness(exit, manifest_id(stop), stopped)?;
        if released == Pass && !route.exit(manifest_id(stop), released) {
            return None;
        }
    }
    let (own, recovered) = history.local(recheck, exit, released)?;
    Some(
        json!({"error":null,"holder":holder.map(|v|v.0),"held":route.held(),
        "attempts":attempts,"stopped":grade_name(stopped),"exit":grade_name(released),
        "own":grade_name(own),"recovered":grade_name(recovered)}),
    )
}

/// Decode one history without granting access to the route or to any device.
pub fn reply(line: &mut [u8]) -> Value {
    parse(line)
        .and_then(|v| review(&v))
        .unwrap_or_else(|| json!({"error":"invalid_visibility"}))
}
