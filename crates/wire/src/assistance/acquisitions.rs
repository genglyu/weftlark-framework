//! Local, frozen provenance for the original captures in an assistance record.
//! Keep entry and supervision separate. Later evidence can veto completion
//! without changing the original admission decision.
use super::Evidence;
use crate::{lock::hex, usage::hash};
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::Digest;
use weftlark::Grade::{self, Fail, Pass, Unknown};

#[derive(Default)]
pub(super) struct Captures {
    pub ids: Evidence,
    incomplete: bool,
}

impl Captures {
    fn insert(
        &mut self,
        key: &Value,
        resolve: &impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
    ) -> Option<()> {
        // Retain both the reported bundle and all of its original frames.
        let roots = resolve(&hash(key)?).unwrap_or_default();
        self.incomplete |= roots.is_empty();
        self.ids.insert(key.as_str()?.to_owned());
        self.ids.extend(roots.iter().map(hex));
        Some(())
    }

    pub fn compare(&self, read: &Self) -> Grade {
        if !self.ids.is_disjoint(&read.ids) {
            Fail
        } else if !self.ids.is_empty() && (read.incomplete || self.incomplete) {
            Unknown
        } else {
            Pass
        }
    }
}

#[derive(Default)]
pub(super) struct Acquisitions {
    pub read: Captures,
    pub first: Captures,
    pub watch: Captures,
}

impl Acquisitions {
    pub fn collect(
        data: &Value,
        resolve: impl Fn(&Digest) -> Option<BTreeSet<Digest>>,
    ) -> Option<Self> {
        let mut records = Self::default();
        if !data["read"].is_null() {
            for name in ["remote", "local"] {
                records.read.insert(&data["read"][name]["raw"], &resolve)?;
            }
        }
        let action = &data["action"];
        if !action.is_null() {
            for fact in action["first"]["facts"].as_object()?.values() {
                records.first.insert(&fact["evidence"], &resolve)?;
            }
            for check in action["watch"].as_array()? {
                for fact in check["facts"].as_object()?.values() {
                    records.watch.insert(&fact["evidence"], &resolve)?;
                }
            }
        }
        Some(records)
    }
}
