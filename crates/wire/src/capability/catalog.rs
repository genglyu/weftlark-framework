//! Optional native host adapter for local registries. No transport or I/O.
use super::{Failure, Plan, VERSION, resolve, validate};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Digest;

/// Fixed application requirements plus fresh host data for an admission.
pub struct Request {
    pub scope: Value,
    pub goal: Value,
    pub at_ns: u64,
    pub busy: BTreeSet<String>,
    pub budget: u32,
}

/// A probe supplies a descriptor and a local handle. The handle can be an
/// enum, borrowed driver, or opaque handle into a platform registry.
pub struct Registration<H> {
    pub name: String,
    pub offer: Value,
    pub handle: H,
}

/// Captured endpoints and reviews. Discard this snapshot after a bus change.
pub struct Catalog<H> {
    packet: Value,
    handles: BTreeMap<String, H>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum AttachError<E> {
    Refused(Failure),
    Changed,
    Connect(E),
}

impl<H> Catalog<H> {
    /// Use a new inventory at activation. Missing reviews remain missing.
    /// A provider name repeated by separate probes invalidates the snapshot.
    pub fn discover(
        request: Request,
        endpoints: impl IntoIterator<Item = Registration<H>>,
        mut review: impl FnMut(&str, &Value, &H) -> Option<Value>,
    ) -> Result<Self, Failure> {
        let mut handles = BTreeMap::new();
        let mut packet = json!({
            "capability": VERSION, "scope":request.scope, "goal":request.goal,
            "at_ns":request.at_ns.to_string(), "budget":request.budget, "busy":request.busy,
            "offers":{}, "checks":{}
        });
        for Registration {
            name,
            offer,
            handle,
        } in endpoints
        {
            packet["offers"][&name] = offer;
            if handles.insert(name, handle).is_some() {
                return Err(Failure::Invalid);
            }
        }
        validate::snapshot(&packet)?;
        for (name, handle) in &handles {
            if let Some(proof) = review(name, &packet["offers"][name], handle) {
                packet["checks"][name] = proof;
            }
        }
        validate::snapshot(&packet)?;
        Ok(Self { packet, handles })
    }

    /// Archive this alongside the selected plan. Local handles stay private.
    pub fn packet(&self) -> &Value {
        &self.packet
    }

    /// Move the snapshot to the archive without retaining the local handles.
    pub fn into_packet(self) -> Value {
        self.packet
    }

    pub fn resolve(&self) -> Result<Plan, Failure> {
        resolve(&self.packet)
    }

    /// Re-solve on the newly enumerated catalog. Only after an identity
    /// match can the caller connect passive services from these handles.
    /// Use the returned plan for the new binding's live guard.
    pub fn attach<'a, T, E>(
        &'a self,
        expected: Digest,
        mut connect: impl FnMut(&'a H, BTreeMap<&str, T>) -> Result<T, E>,
    ) -> Result<(Plan, T), AttachError<E>> {
        let checked = self.resolve().map_err(AttachError::Refused)?;
        if checked.id() != expected {
            return Err(AttachError::Changed);
        }
        let ports = checked
            .assemble(|key, inputs| connect(&self.handles[key], inputs))
            .map_err(AttachError::Connect)?;
        Ok((checked, ports))
    }
}
