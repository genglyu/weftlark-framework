//! Optional reconciliation with the original station reservation.
//! The reader's answer and the senders' liabilities are never edited here.
use super::{Ids, batch, id};
use crate::lock::fields;
use crate::membership;
use crate::parse::time;
use serde_json::{Value, json};
use std::collections::BTreeSet;
use weftlark::Digest;

fn remember(used: &mut Ids, record: &Value) {
    used.insert(id(record));
    for key in ["scope", "pin", "manifest", "plan"] {
        if let Some(value) = record[key].as_str() {
            used.insert(value.to_owned());
        }
    }
}

// Even a rejected exit attempt consumes submitted evidence. Inspect every
// entry regardless of earlier collisions, including across the two maps.
fn fresh(used: &mut Ids, event: &Value) -> Option<bool> {
    let mut independent = true;
    for key in ["members", "claims"] {
        for proof in event[key].as_object()?.values() {
            independent &= used.insert(proof.as_str()?.to_owned());
        }
    }
    Some(independent)
}

enum Reservation<'a> {
    Unknown,
    Held(&'a Value),
    Released,
}

fn reconcile<'a>(
    plan: &Value,
    q: &Value,
    checked: u64,
    history: &'a Value,
    used: &mut Ids,
) -> Option<Reservation<'a>> {
    let mut result = Reservation::Unknown;
    if history.is_null() {
        return Some(result);
    }
    let log = membership::review(history)?;
    let scope = &history["scope"];
    if scope["owner"] != q["keeper"]
        || ["world", "run", "clock", "clock_epoch"]
            .iter()
            .any(|k| scope[*k] != plan[*k])
    {
        return Some(result);
    }
    used.insert(id(scope));
    for (event, outcome) in history["events"]
        .as_array()?
        .iter()
        .zip(log["results"].as_array()?)
    {
        remember(used, event);
        let ok = outcome["code"] == "ok";
        match event["op"].as_str()? {
            "bind" => {
                let s = &event["selection"];
                remember(used, s);
                let members = s["members"].as_object()?;
                for member in members.values() {
                    remember(used, member);
                }
                let claims = s["claims"].as_array()?;
                if ok
                    && s["job"] == q["order"]
                    && id(s) == q["occupancy"]
                    && members.contains_key(q["keeper"].as_str()?)
                    && claims.contains(&q["station"])
                    && claims.contains(&q["target"])
                    && time(&event["at_ns"])? <= time(&q["accepted_ns"])?
                {
                    result = Reservation::Held(&s["claims"]);
                }
            }
            "release" => {
                let independent = fresh(used, event)?;
                if ok
                    && independent
                    && matches!(result, Reservation::Held(_))
                    && event["job"] == q["order"]
                    && event["pin"] == q["occupancy"]
                    && time(&event["sampled_ns"])? > checked
                {
                    // Later jobs may already own these resources. We report
                    // only the original commitment, not global availability.
                    return Some(Reservation::Released);
                }
            }
            _ => {}
        }
    }
    Some(result)
}

/// Join one question to a separate Membership 1 ledger. The default
/// assumes canonical original acquisition IDs, just like [super::review].
pub fn review_station(data: &Value) -> Option<Value> {
    review_station_with_origins(data, |key| Some(BTreeSet::from([*key])))
}

/// As [review_station], resolving repackaged acquisitions against a frozen
/// local index. An exit cannot borrow any of the underlying captures.
pub fn review_station_with_origins(
    data: &Value,
    origins: impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
) -> Option<Value> {
    if !fields(data, &["inquiry", "question", "history"]) {
        return None;
    }
    let inquiry = &data["inquiry"];
    let plan = &inquiry["plan"];
    let name = data["question"].as_str()?;
    let q = plan["questions"].get(name)?;
    let mut used = Ids::new();
    let report = batch(inquiry, &mut used, &origins)?;
    let mut checked = time(&q["accepted_ns"])?;
    for slot in inquiry["slots"].as_array()? {
        if let Some(answer) = slot["answers"].get(name) {
            checked = checked.max(time(&answer["checked_ns"])?);
        }
    }
    let (station, outstanding) = match reconcile(plan, q, checked, &data["history"], &mut used)? {
        Reservation::Unknown => ("unknown", Value::Null),
        Reservation::Held(claims) => ("held", claims.clone()),
        Reservation::Released => ("released", json!([])),
    };
    Some(json!({
        "error": null,
        "question": name,
        "answer": report["questions"][name],
        "held": report["slots"].as_array()?.last()?["held"],
        "station": station,
        "outstanding": outstanding
    }))
}
