//! Additional checks on a separate, independently authorized Use 2 action.
use super::{Evidence, Findings, acquisitions::Acquisitions, id, optional};
use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, time};
use crate::usage::guard_seal;
use serde_json::Value;
use std::collections::BTreeMap;
use weftlark::Grade::{self, Fail, Pass, Unknown};

// These values identify installations, plans and requirements. They
// cannot double as observations, receipts or independent effect proofs.
pub(super) fn retain_intent(intent: &Value, ids: &mut Evidence) -> Option<()> {
    let binding = manifest_id(intent);
    ids.insert(hex(&binding));
    for key in ["pin", "plan", "membership", "action"] {
        if let Some(value) = intent[key].as_str() {
            ids.insert(value.to_owned());
        }
    }
    for (group, key) in [("requirements", "mapping"), ("guards", "contract")] {
        for (name, record) in intent[group].as_object()? {
            if group == "guards" {
                ids.insert(hex(&guard_seal(&binding, name)));
            }
            ids.insert(id(record));
            ids.insert(record[key].as_str()?.to_owned());
        }
    }
    Some(())
}

fn reused_guard(check: &Value, earlier: &Evidence, first: bool) -> bool {
    check["coverage"]
        .as_object()
        .into_iter()
        .flatten()
        .any(|(name, c)| {
            (!first || name != "custody")
                && c["proof"].as_str().is_some_and(|p| earlier.contains(p))
        })
}

pub(super) fn admission(
    p: &Value,
    checked: &Value,
    read: Grade,
    custody: Grade,
    earlier: &Evidence,
    captures: &Acquisitions,
    notes: &mut Findings,
) -> Option<Grade> {
    let a = &p["action"];
    if a.is_null() {
        return Some(notes.mark(Unknown, "no_action"));
    }
    let q = &p["request"];
    let i = &a["intent"];
    let first = &a["first"];
    let g = &i["guards"]["custody"];
    let coverage = &first["coverage"]["custody"];
    let local = grade(&checked["first"]["verdict"])?;
    let freshness = captures.first.compare(&captures.read);
    let answer = if read == Fail || custody == Fail || local == Fail {
        notes.mark(Fail, "veto")
    } else if ["run", "clock", "clock_epoch"]
        .iter()
        .any(|k| i[*k] != q[*k])
        || i["member"] != q["consumer"]
        || i["task"] != q["order"]
        || i["resource"] == q["channel"]
        || i["pin"] == q["read_pin"]
        || i["pin"] == q["route"]
        || i["membership"] == q["read_pin"]
        || i["membership"] == q["route"]
        || time(&i["accepted_ns"])? < time(&q["decision_ns"])?
    {
        notes.mark(Fail, "action_binding")
    } else if freshness == Fail {
        notes.mark(Fail, "shared_capture")
    } else if !captures.first.ids.is_disjoint(earlier) || reused_guard(first, earlier, true) {
        notes.mark(Fail, "old_evidence")
    } else if altered_proof(std::iter::once(first), &captures.first.ids) {
        notes.mark(Fail, "guard_proof_reuse")
    } else if read != Pass || custody != Pass {
        notes.mark(Unknown, "handoff_unproved")
    } else if freshness == Unknown {
        notes.mark(Unknown, "missing_origins")
    } else if g.is_null() || coverage.is_null() || local != Pass {
        notes.mark(Unknown, "action_unproved")
    } else if g["contract"] != p["custody"]["conclusion"]
        || g["source"] != q["keeper"]
        || g["since_ns"] != p["read"]["used_ns"]
        || g["mode"] != "interlock"
        || coverage["proof"] != id(&p["custody"])
    {
        notes.mark(Fail, "custody_action_binding")
    } else {
        Pass
    };
    Some(answer)
}

fn retain(check: &Value, ids: &mut Evidence) {
    ids.insert(id(check));
    for (key, proof, binding) in [
        ("facts", "evidence", "mapping"),
        ("coverage", "proof", "seal"),
    ] {
        if let Some(map) = check[key].as_object() {
            for field in map.values() {
                ids.insert(id(field));
                for item in [proof, binding] {
                    if let Some(p) = field[item].as_str() {
                        ids.insert(p.to_owned());
                    }
                }
            }
        }
    }
}

// The same interval can be replayed. A changed claim (even one more ns)
// must reference its own record, for every guard, including authority.
fn altered_proof<'a>(checks: impl Iterator<Item = &'a Value>, captures: &Evidence) -> bool {
    let mut records = BTreeMap::new();
    for check in checks {
        for (name, field) in check["coverage"].as_object().into_iter().flatten() {
            if let Some(proof) = field["proof"].as_str()
                && let Some(previous) = records.insert(proof, (name, field))
                && previous != (name, field)
            {
                return true;
            }
        }
    }
    records.keys().any(|key| captures.contains(*key))
}

// An observed result and even a recorded write cannot repair an earlier
// refusal. Keep all proof identities separate from the return witnesses.
pub(super) fn outcome(
    p: &Value,
    checked: &Value,
    admission: Grade,
    captures: Acquisitions,
    ids: &mut Evidence,
    notes: &mut Findings,
) -> Option<Grade> {
    let a = &p["action"];
    let result = &p["outcome"];
    let watch_origins = captures.watch.compare(&captures.read);
    let mut compromised = false;
    if !a.is_null() {
        let watch = a["watch"].as_array()?;
        if watch_origins != Pass {
            notes.mark(
                watch_origins,
                if watch_origins == Fail {
                    "watch_shared_capture"
                } else {
                    "watch_missing_origins"
                },
            );
        }
        compromised = !captures.watch.ids.is_disjoint(ids)
            || watch.iter().any(|c| reused_guard(c, ids, false));
        let mut controls = captures.first.ids;
        controls.extend(captures.watch.ids);
        compromised |= altered_proof(std::iter::once(&a["first"]).chain(watch), &controls);
        ids.extend(controls);
        ids.insert(id(a));
        retain(&a["first"], ids);
        for c in watch {
            retain(c, ids);
        }
        if let Some(proof) = a["actual"]["proof"].as_str() {
            ids.insert(id(&a["actual"]));
            ids.insert(a["actual"]["intent"].as_str()?.to_owned());
            compromised |= !ids.insert(proof.to_owned());
        }
        if compromised {
            notes.mark(Unknown, "action_proof_reuse");
        }
    }
    if result.is_null() {
        return Some(notes.mark(Unknown, "no_outcome"));
    }
    if !fields(
        result,
        &["request", "intent", "sampled_ns", "state", "proof"],
    ) || !digest(&result["request"])
        || !digest(&result["intent"])
        || !optional(&result["proof"], digest)
    {
        return None;
    }
    let sampled = time(&result["sampled_ns"])?;
    let state = grade(&result["state"])?;
    ids.insert(id(result));
    ids.insert(result["request"].as_str()?.to_owned());
    ids.insert(result["intent"].as_str()?.to_owned());
    let independent = result["proof"]
        .as_str()
        .is_some_and(|p| ids.insert(p.to_owned()));
    if a.is_null()
        || !independent
        || result["request"] != id(&p["request"])
        || result["intent"] != id(&a["intent"])
    {
        return Some(notes.mark(Unknown, "outcome_unbound"));
    }
    if state == Fail {
        return Some(notes.mark(Fail, "outcome_failed"));
    }
    if state != Pass
        || admission != Pass
        || watch_origins != Pass
        || checked["actual"]["reason"] != "confirmed"
        || compromised
    {
        return Some(notes.mark(Unknown, "outcome_unproved"));
    }
    let end = time(&a["actual"]["at_ns"])? + time(&a["intent"]["tick_ns"])?;
    let history = checked["watch"].as_array()?;
    let last = history.last().unwrap_or(&checked["first"]);
    if history.iter().any(|w| w["verdict"] != "pass")
        || time(&last["next_ns"]).is_none_or(|next| next <= end)
        || a["watch"]
            .as_array()?
            .iter()
            .any(|w| time(&w["at_ns"]).is_none_or(|t| t > sampled))
        || sampled < end
    {
        return Some(notes.mark(Unknown, "outcome_window"));
    }
    Some(Pass)
}
