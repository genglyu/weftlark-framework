//! Optional directory for one recipient and one trusted Collective 1 snapshot.
//! Build it from the complete current set of authorized source records. Rebuild
//! on change. Neither a listing nor verified bytes grant selection or execution.
//! Use the strict wire parser on incoming JSON, and keep this off the control loop.
use super::{context, id, learning, linked_origin, origin, retains_base, unit, valid_members};
use crate::lock::{hash, hex, manifest_id, valid_contract};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Digest;
use weftlark::visibility::body::Variant;

/// Example local layout for a selected Collective 1 memory. The receiver
/// supplies the approved selection for this context and opens the actual
/// bytes (or indexes). This cannot approve a donor's selection or execute code.
/// Match against the independently observed context with body::select next.
pub fn load_body(
    record: &Value,
    expected_selection: Digest,
    family: &[u8],
    program: &[u8],
    parameters: &[u8],
) -> Result<Variant, &'static str> {
    if !origin(record) || !valid_contract(&record["release"]["contract"]) {
        return Err("invalid_collective");
    }
    if manifest_id(&record["selection"]) != expected_selection
        || !super::linked_unit(record, "memory")
    {
        return Err("wrong_selection");
    }
    let variant = Variant {
        family: hash(family),
        context: manifest_id(&record["context"]),
        program: hash(program),
        parameters: hash(parameters),
        selection: expected_selection,
    };
    let unit = &record["unit"];
    if unit["portable"]["body.family"] != hex(&variant.family)
        || unit["portable"]["body.project"] != hex(&variant.program)
        || unit["local"] != hex(&variant.parameters)
    {
        return Err("wrong_artifact");
    }
    Ok(variant)
}

/// Which Collective 1 comparison to consider, before fitting and review.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Route {
    /// All local portable entries survive unchanged. A mapping is still needed.
    Transfer,
    /// Direct replacement would remove or overwrite at least one entry.
    Merge,
}

/// A matching source, retained even when another source offers identical bytes.
pub struct Offer<'a> {
    record: &'a Value,
    pin: Digest,
    route: Route,
    same_structure: bool,
}

impl Offer<'_> {
    /// Full, already disclosed origin metadata. No private fit bytes.
    pub fn origin(&self) -> &Value {
        self.record
    }

    pub fn id(&self) -> Digest {
        self.pin
    }

    pub fn route(&self) -> Route {
        self.route
    }

    /// Equal structures alone establish neither equal calibration nor suitability.
    pub fn same_structure(&self) -> bool {
        self.same_structure
    }

    /// Read each distinct portable object once, including cached objects. The
    /// host controls disclosure, retrieval limits and any nested index format.
    /// Only a complete, verified top-level set can be returned.
    pub fn fetch(
        &self,
        mut read: impl FnMut(&str) -> Option<Vec<u8>>,
    ) -> Result<BTreeMap<String, Vec<u8>>, &'static str> {
        let mut objects = BTreeMap::new();
        for value in portable(self.record).values() {
            let key = value.as_str().ok_or("invalid_collective")?;
            if objects.contains_key(key) {
                continue;
            }
            let bytes = read(key).ok_or("missing_artifact")?;
            if hex(&hash(&bytes)) != key {
                return Err("artifact_mismatch");
            }
            objects.insert(key.to_owned(), bytes);
        }
        Ok(objects)
    }
}

fn portable(record: &Value) -> &serde_json::Map<String, Value> {
    record["unit"]["portable"]
        .as_object()
        .expect("validated origin")
}

// The world and component are fixed by the catalog. Domains of one donor
// remain independent. Index entries never own or duplicate a payload.
type Source<'a> = (&'a str, &'a str);

/// Receiver-side discovery only. Repeated relays cannot vote or undo a conflict.
pub struct Catalog<'a> {
    target: &'a Value,
    base: &'a Value,
    part: &'a str,
    pins: BTreeMap<Source<'a>, Option<Digest>>,
    offers: BTreeMap<Source<'a>, Offer<'a>>,
    slots: BTreeMap<&'a str, BTreeSet<Source<'a>>>,
}

impl<'a> Catalog<'a> {
    /// The host supplies the recipient's current context and selected base unit
    /// for this component, from independently checked records.
    pub fn new(
        target: &'a Value,
        base_unit: &'a Value,
        part: &'a str,
    ) -> Result<Self, &'static str> {
        if !learning::learnable(part) || !context(target) || !unit(base_unit) {
            return Err("invalid_collective");
        }
        if !valid_members(target) || base_unit["context"] != id(target) {
            return Err("wrong_context");
        }
        Ok(Self {
            target,
            base: &base_unit["portable"],
            part,
            pins: BTreeMap::new(),
            offers: BTreeMap::new(),
            slots: BTreeMap::new(),
        })
    }

    /// The host checks the real Lock 1 release, history and approval independently.
    /// Only the static contract can be checked here without a running platform.
    /// The pin must come from an independent list of allowed current origins.
    /// A conflicting valid publication suppresses the whole source in this
    /// snapshot, even if one publication fails a later compatibility check.
    pub fn offer(&mut self, record: &'a Value, expected: Digest) -> Result<(), &'static str> {
        if !origin(record) || !valid_contract(&record["release"]["contract"]) {
            return Err("invalid_collective");
        }
        if manifest_id(record) != expected || !linked_origin(record, self.target, self.part) {
            return Err("wrong_origin");
        }
        let ctx = &record["context"];
        let source = (
            ctx["subject"].as_str().ok_or("invalid_collective")?,
            ctx["domain"].as_str().ok_or("invalid_collective")?,
        );
        let current = self.pins.entry(source).or_insert(Some(expected));
        if *current != Some(expected) {
            *current = None;
            self.offers.remove(&source);
            return Err("conflicting_origin");
        }
        if ctx["interface"] != self.target["interface"] {
            return Err("incompatible_interface");
        }
        let shared = portable(record);
        let private = [
            &record["unit"]["local"],
            &ctx["calibration"],
            &ctx["adapter"],
        ];
        if shared.values().any(|key| private.contains(&key)) {
            return Err("private_reference");
        }
        let route = if retains_base(self.base, &record["unit"]["portable"]) {
            Route::Transfer
        } else {
            Route::Merge
        };
        self.offers.insert(
            source,
            Offer {
                record,
                pin: expected,
                route,
                same_structure: ctx["structure"] == self.target["structure"],
            },
        );
        for slot in shared.keys() {
            self.slots.entry(slot).or_default().insert(source);
        }
        Ok(())
    }

    /// Exact slot match, ordered by donor and domain. Ordering conveys no preference.
    pub fn lookup(&self, slot: &str) -> impl Iterator<Item = &Offer<'a>> {
        self.slots
            .get(slot)
            .into_iter()
            .flatten()
            .filter_map(|source| self.offers.get(source))
    }
}
