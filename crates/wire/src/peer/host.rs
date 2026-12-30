//! Read-only graph checks on the host side of the peer observation example.
use super::{port, record::SLOTS, review};
use crate::membership::{Host, Lease, Refusal};
use serde_json::Value;
use std::collections::{BTreeMap as Map, BTreeSet as Set};

struct Branch<'a> {
    provider: &'a str,
    offer: &'a Value,
    members: Set<&'a str>,
}

// Look at every selected upstream member, even when adapters change names.
// The two views of one camera may overlap. The station witness must be
// separate from the camera branches and the target's local sensing chain.
fn check_inputs(inputs: &Map<&str, Branch<'_>>, q: &Value) -> Result<(), Refusal> {
    if inputs.len() != SLOTS.len() {
        return Err(Refusal::Changed);
    }
    for role in SLOTS {
        let branch = inputs.get(role).ok_or(Refusal::Changed)?;
        if q["providers"][role] != branch.provider
            || Some(&branch.offer["port"]) != port(role).as_ref()
        {
            return Err(Refusal::Changed);
        }
    }
    let witness = &inputs["witness"].members;
    if ["anchor", "local", "relative"]
        .iter()
        .any(|role| !witness.is_disjoint(&inputs[role].members))
    {
        return Err(Refusal::Changed);
    }
    Ok(())
}

/// An example application extension implemented with the public Host API.
pub trait PeerReview {
    /// Inspect a complete receiver-owned question and all its deliveries at
    /// the host's current time. Never calls a provider or consumes a claim.
    /// The caller authenticates the input, verifies physical roots and
    /// preserves all conflicts. Success here is not permission to act.
    fn review_peer<T>(
        &self,
        lease: &Lease<T>,
        now_ns: u64,
        question: &Value,
        deliveries: &Value,
    ) -> Result<Value, Refusal>;
}

impl<H> PeerReview for Host<H> {
    fn review_peer<T>(
        &self,
        lease: &Lease<T>,
        now_ns: u64,
        question: &Value,
        deliveries: &Value,
    ) -> Result<Value, Refusal> {
        self.inspect_selection(
            lease,
            now_ns,
            |step, offer, inputs: Map<&str, Branch<'_>>| {
                if !matches!(
                    offer["kind"].as_str(),
                    Some("sensor" | "adapter" | "service")
                ) || offer["port"]["mode"] != "observe"
                {
                    return Err(Refusal::Changed);
                }
                if step.index == 0 {
                    if !super::record::question(question) {
                        return Err(Refusal::Invalid);
                    }
                    if question["pin"] != lease.pin()
                        || !lease.candidate().selection()["claims"]
                            .as_array()
                            .is_some_and(Vec::is_empty)
                        || offer["kind"] != "adapter"
                        || Some(&offer["port"]) != port("review").as_ref()
                    {
                        return Err(Refusal::Changed);
                    }
                    check_inputs(&inputs, question)?;
                }
                let mut members = Set::new();
                for mut child in inputs.into_values() {
                    if child.members.len() > members.len() {
                        std::mem::swap(&mut members, &mut child.members);
                    }
                    members.extend(child.members);
                }
                members.insert(step.member);
                Ok(Branch {
                    provider: step.provider,
                    offer,
                    members,
                })
            },
        )?;
        review(now_ns, question, deliveries).ok_or(Refusal::Invalid)
    }
}
