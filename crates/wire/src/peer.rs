//! Read-only peer observations. This is a worked 0.2 application contract,
//! not a writer, a localization solver or a required protocol profile.
mod host;
mod observations;
mod record;
pub use host::PeerReview;
pub use observations::ObservationSet;

use crate::lock::{fields, hex, manifest_id};
use crate::parse::{parse, time};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet as Set};
use weftlark::MAX_TIME;

/// Capability 1 port from the application descriptors in protocol/examples/cooperation/peer-ports.json.
/// No vendor API, fixed set of sensors or protocol checkout at build time.
pub fn port(role: &str) -> Option<Value> {
    let (result, meaning) = match role {
        "review" => ("support_set", "conditional_only"),
        "local" => ("target_prior", "target_candidates"),
        "anchor" => ("observer_place", "marker_to_observer"),
        "relative" => ("target_relative", "observer_to_target"),
        "witness" => ("observer_presence", "observer_in_place"),
        _ => return None,
    };
    let mut p = json!({
        "interface":format!("peer.{role}"), "revision":"1", "mode":"observe",
        "frame":"query", "unit":"hypothesis", "result":result, "on_loss":"withhold",
        "meaning":meaning
    });
    let schema = hex(&manifest_id(&p));
    p.as_object_mut()?.remove("meaning");
    p["schema"] = Value::String(schema);
    Some(p)
}

fn belongs(q: &Value, seal: &str, f: &Value, role: &str) -> bool {
    let (observer, observed, applies) = match role {
        "anchor" => ("observer", "marker", "observer"),
        "relative" => ("observer", "target", "target"),
        "witness" => ("witness", "observer", "observer"),
        _ => return false,
    };
    f["question"] == seal
        && f["provider"] == q["providers"][role]
        && f["observer"] == q[observer]
        && f["observed"] == q[observed]
        && f["applies_to"] == q[applies]
}

#[derive(Default)]
struct Findings {
    reasons: Set<&'static str>,
    conflict: bool,
}

impl Findings {
    fn veto(&mut self, reason: &'static str) {
        self.reasons.insert(reason);
    }
    fn contradiction(&mut self, reason: &'static str) {
        self.conflict = true;
        self.veto(reason);
    }
}

type Facts<'a> = BTreeMap<&'a str, Option<&'a Value>>;

// Group by the role in a frozen question. Arrival metadata never changes a
// fact's identity or refreshes its lifetime. Keep conflicts order-independent.
fn collect<'a>(
    now: u64,
    q: &Value,
    seal: &str,
    deliveries: &'a [Value],
    finding: &mut Findings,
) -> Option<(bool, Facts<'a>)> {
    let from = time(&q["from_ns"])?;
    let at = time(&q["at_ns"])?;
    let current = from <= at && at <= now && now < time(&q["until_ns"])?;
    if !current {
        finding.veto("question_time");
    }
    if q["alignment"].is_null() {
        finding.veto("alignment_unknown");
    }
    // Without a common reference even contrary labels need not disagree.
    // Still validate the shape of every delivery below.
    let comparable = current && !q["alignment"].is_null();
    if q["independence"].is_null() {
        finding.veto("independence_unknown");
    }
    if q["roots"].is_null() {
        finding.veto("roots_unknown");
    }
    let mut facts = Facts::new();
    for d in deliveries {
        if !record::delivery(d) {
            return None;
        }
        if !comparable {
            continue;
        }
        let f = &d["fact"];
        let role = f["predicate"].as_str()?;
        if !belongs(q, seal, f, role) {
            finding.veto("unbound_fact");
            continue;
        }
        let lower = time(&f["sampled_ns"])?;
        let upper = time(&f["latest_ns"])?;
        let received = time(&d["received_ns"])?;
        if lower < from
            || upper < lower
            || upper > at
            || upper > received
            || received > now
            || now >= time(&f["until_ns"])?
        {
            finding.veto("observation_time");
            continue;
        }
        if f["roots"].is_null() {
            finding.veto("roots_unknown");
        }
        let slot = facts.entry(role).or_insert(Some(f));
        if *slot != Some(f) {
            *slot = None;
            finding.contradiction("different_facts");
        }
    }
    Some((comparable, facts))
}

fn strings(v: &Value) -> impl Iterator<Item = &str> {
    v.as_array().into_iter().flatten().filter_map(Value::as_str)
}

// Raw acquisitions and causal roots are separate identity spaces. Restrict
// the independence claim to the witness versus the entire other chain.
fn common<'a>(q: &'a Value, facts: &Facts<'a>, field: &str) -> Set<&'a str> {
    let get = |role: &str| facts.get(role).copied().flatten();
    let Some(w) = get("witness") else {
        return Set::new();
    };
    let witness: Set<_> = strings(&w[field]).collect();
    [Some(q), get("anchor"), get("relative")]
        .into_iter()
        .flatten()
        .flat_map(|v| strings(&v[field]))
        .filter(|v| witness.contains(v))
        .collect()
}

fn project<'a>(q: &Value, facts: &Facts<'a>, finding: &mut Findings) -> Option<Set<&'a str>> {
    let get = |role: &str| facts.get(role).copied().flatten();
    let support = |role: &str| {
        get(role)
            .map(|f| strings(&f["support"]).collect::<Set<_>>())
            .unwrap_or_default()
    };
    let anchors = support("anchor");
    let witnesses = support("witness");
    if anchors.len() != 1 {
        finding.veto("anchor_not_unique");
    }
    if witnesses.len() != 1 {
        finding.veto("witness_not_unique");
    }
    if !anchors.is_empty() && !witnesses.is_empty() && anchors.is_disjoint(&witnesses) {
        finding.contradiction("observer_conflict");
    }
    let relations = get("relative").and_then(|f| f["support"].as_array());
    match relations {
        None => finding.veto("missing_relative"),
        Some(r) if r.is_empty() => finding.veto("empty_relative"),
        _ => {}
    }
    let prior: Set<_> = strings(&q["before"]).collect();
    if prior.is_empty() {
        finding.veto("no_prior");
    }
    let a = get("anchor")?;
    let r = get("relative")?;
    let frames: Set<_> = strings(&a["raw"]).collect();
    if strings(&r["raw"]).any(|frame| frames.contains(frame))
        && (time(&a["latest_ns"])? < time(&r["sampled_ns"])?
            || time(&r["latest_ns"])? < time(&a["sampled_ns"])?)
    {
        finding.contradiction("capture_time_conflict");
        return None;
    }
    let relations = relations?;
    let mut visual = Set::new();
    for pair in relations {
        let target = pair[1].as_str()?;
        if anchors.contains(pair[0].as_str()?) && prior.contains(target) {
            visual.insert(target);
        }
    }
    if visual.is_empty() && !prior.is_empty() && !anchors.is_empty() && !relations.is_empty() {
        finding.contradiction("geometry_conflict");
    } else if visual.len() > 1 {
        finding.veto("target_not_unique");
    }
    Some(visual)
}

/// Review a full, receiver-owned snapshot. A conditional result narrows a
/// set under the stated assumptions. It grants no authority. Do not treat
/// a new subset of the same deliveries as a way to clear a previous veto.
/// Returns None for malformed input. Use [PeerReview::review_peer] for a live lease.
pub fn review(now_ns: u64, question: &Value, deliveries: &Value) -> Option<Value> {
    if now_ns > MAX_TIME || !record::question(question) {
        return None;
    }
    let seal = hex(&manifest_id(question));
    let mut finding = Findings::default();
    let (comparable, facts) = collect(
        now_ns,
        question,
        &seal,
        deliveries.as_array()?,
        &mut finding,
    )?;
    let shared_raw = common(question, &facts, "raw");
    let shared_roots = common(question, &facts, "roots");
    if !shared_raw.is_empty() {
        finding.veto("shared_raw");
    }
    if !shared_roots.is_empty() {
        finding.veto("shared_roots");
    }
    let visual = if comparable {
        project(question, &facts, &mut finding)
    } else {
        None
    };
    let selected = visual
        .as_ref()
        .filter(|s| s.len() == 1 && finding.reasons.is_empty())
        .and_then(|s| s.first().copied());
    let status = if finding.conflict {
        "conflict"
    } else if selected.is_some() {
        "conditional"
    } else {
        "unknown"
    };
    let before = &question["before"];
    let after = selected.map_or_else(|| before.clone(), |id| json!([id]));
    Some(json!({
        "error":null, "question":seal,"now_ns":now_ns.to_string(), "status":status,
        "before":before,"visual":visual,"after":after,"selected":selected,
        "shared_raw":shared_raw,"shared_roots":shared_roots,"reasons":finding.reasons
    }))
}

/// One offline snapshot, including the local question and receipt times.
pub fn reply(bytes: &mut [u8]) -> Value {
    parse(bytes)
        .filter(|v| fields(v, &["now_ns", "question", "deliveries"]))
        .and_then(|v| review(time(&v["now_ns"])?, &v["question"], &v["deliveries"]))
        .unwrap_or_else(|| json!({"error":"invalid_peer"}))
}
