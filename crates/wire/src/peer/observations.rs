//! Optional receiver-owned archive for one question. A trusted local graph
//! can expose shared dependencies that are absent from the live port graph.
use super::{PeerReview, belongs, record};
use crate::lock::{digest, fields, hex, manifest_id};
use crate::membership::{Host, Lease, Refusal};
use crate::parse::token;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Id;

fn valid_manifest(v: &Value) -> bool {
    fields(v, &["assessment", "parents"])
        && digest(&v["assessment"])
        && v["parents"].as_object().is_some_and(|m| {
            m.iter()
                .all(|(node, parents)| Id::is_token(node) && record::ordered(parents, token))
        })
}

// An explicit empty list is a reviewed leaf. Missing and cyclic branches
// cannot be treated as leaves. No recursion on user-supplied graph depth.
fn roots<'a>(parents: &'a Value, start: &'a str) -> Result<Value, Refusal> {
    let mut stack = vec![(start, false)];
    let mut active = BTreeSet::new();
    let mut done = BTreeSet::new();
    let mut leaves = BTreeSet::new();
    while let Some((node, exit)) = stack.pop() {
        if exit {
            active.remove(node);
            done.insert(node);
        } else if !done.contains(node) {
            let dependencies = parents[node].as_array().ok_or(Refusal::Changed)?;
            if !active.insert(node) {
                return Err(Refusal::Changed);
            }
            stack.push((node, true));
            if dependencies.is_empty() {
                leaves.insert(node);
            } else {
                for parent in dependencies {
                    stack.push((parent.as_str().ok_or(Refusal::Invalid)?, false));
                }
            }
        }
    }
    Ok(json!(leaves))
}

/// A single append-only observation set. The receiver supplies the approved
/// dependency manifest and keeps the originals and previous findings. Limit
/// input sizes and retire the question on overflow rather than trimming it.
pub struct ObservationSet {
    question: Value,
    seal: String,
    expected: BTreeMap<&'static str, Value>,
    deliveries: Value,
}

impl ObservationSet {
    /// Pin local assumptions and independently expand the four selected
    /// providers. The manifest's assessment is an external review reference.
    pub fn new(question: Value, manifest: &Value) -> Result<Self, Refusal> {
        if !record::question(&question) || !valid_manifest(manifest) {
            return Err(Refusal::Invalid);
        }
        if question["independence"] != hex(&manifest_id(manifest)) {
            return Err(Refusal::Changed);
        }
        let mut expected = BTreeMap::new();
        for role in record::SLOTS {
            let id = question["providers"][role]
                .as_str()
                .ok_or(Refusal::Invalid)?;
            expected.insert(role, roots(&manifest["parents"], id)?);
        }
        if expected["local"] != question["roots"] {
            return Err(Refusal::Changed);
        }
        Ok(Self {
            seal: hex(&manifest_id(&question)),
            question,
            expected,
            deliveries: json!([]),
        })
    }

    pub fn question(&self) -> &Value {
        &self.question
    }

    pub fn deliveries(&self) -> &Value {
        &self.deliveries
    }

    fn check(&self, delivery: &Value) -> Result<(), Refusal> {
        if !record::delivery(delivery) {
            return Err(Refusal::Invalid);
        }
        let f = &delivery["fact"];
        let role = f["predicate"].as_str().ok_or(Refusal::Invalid)?;
        if !belongs(&self.question, &self.seal, f, role)
            || self.expected.get(role) != Some(&f["roots"])
        {
            return Err(Refusal::Changed);
        }
        Ok(())
    }

    /// Submit an authenticated delivery with receiver-supplied route and
    /// arrival metadata. Even a rejected record remains in this question.
    /// Ok covers the record's shape, binding and roots only.
    pub fn record(&mut self, delivery: Value) -> Result<(), Refusal> {
        let result = self.check(&delivery);
        self.deliveries
            .as_array_mut()
            .expect("private array")
            .push(delivery);
        result
    }

    /// Recheck every delivery and the current lease. Earlier conflicts
    /// cannot be overcome by sending additional agreeing copies.
    pub fn review<H, T>(
        &self,
        host: &Host<H>,
        lease: &Lease<T>,
        now_ns: u64,
    ) -> Result<Value, Refusal> {
        for d in self.deliveries.as_array().expect("private array") {
            self.check(d)?;
        }
        host.review_peer(lease, now_ns, &self.question, &self.deliveries)
    }
}
