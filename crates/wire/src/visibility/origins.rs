//! Optional local archive checks at the boundary between a matching copy
//! and a proof used by the assistance ledger. No new fields on the wire.
use super::{review_checked, review_view, valid};
use crate::lock::{fields, manifest_id};
use crate::parse::{grade, parse, time};
use crate::usage::hash;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Digest;
use weftlark::Grade::{self, Fail, Pass, Unknown};

/// Provenance of the *additional* evidence for one event, excluding the
/// parent link. Resolve through aliases and all intermediate transformations.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Origin {
    /// Verified by the installer to be independent of the matching branch.
    Independent,
    /// All matching branches actually used, identified by their exact tips.
    Matches(BTreeSet<Digest>),
    /// Archive missing, incomplete, or unable to establish the dependency.
    Unknown,
}

// Local replay envelope only. An untrusted sender must never be allowed
// to supply the evidence archive used to check its own report.
fn replay(input: &Value) -> Option<Value> {
    if !fields(input, &["history", "views", "origins"]) {
        return None;
    }
    let mut archive = BTreeMap::new();
    for (id, record) in input["origins"].as_object()? {
        let content = hash(&Value::String(id.clone()))?;
        let origin = if record.is_null() {
            Origin::Unknown
        } else if record == "independent" {
            Origin::Independent
        } else {
            let mut tips = BTreeSet::new();
            for tip in record.as_array()? {
                if !tips.insert(hash(tip)?) {
                    return None;
                }
            }
            Origin::Matches(tips)
        };
        archive.insert(content, origin);
    }
    review_with_origins(&input["history"], input["views"].as_array()?, |id| {
        archive.get(id).cloned().unwrap_or(Origin::Unknown)
    })
}

/// Decode a local archive replay line. Use [`review_with_origins`] with
/// an independent local resolver at the actual application boundary.
pub fn reply_origins(line: &mut [u8]) -> Value {
    parse(line)
        .and_then(|v| replay(&v))
        .unwrap_or_else(|| json!({"error":"invalid_origins"}))
}

struct Used<'a> {
    source: &'a Value,
    at: u64,
    until: u64,
    matched: Grade,
}

impl Used<'_> {
    fn check(&self, request: &Value, fact: &Value) -> Grade {
        let s = self.source;
        let observer = s["observer"].as_str().expect("validated observer");
        self.matched.and(valid(
            ["world", "run", "clock", "clock_epoch"]
                .iter()
                .all(|k| s[*k] == request[*k])
                && s["subject"] == request["requester"]
                && request["helpers"].get(observer) == Some(&s["pin"])
                && s["pin"] == fact["pin"]
                && time(&fact["at_ns"]) == Some(self.at)
                && time(&fact["until_ns"]).is_some_and(|end| end <= self.until),
        ))
    }
}

/// Check a history with immutable, receiver-owned matching records. Resolve
/// every proof and new local acquisition from an authenticated archive.
/// Missing entries must yield [`Origin::Unknown`]. Only a helper's fact can
/// depend on a matching view. The fact needs its own distinct evidence.
///
/// The caller verifies the physical inputs, the truth of the declared
/// transform and the independence of the archive and station witness.
pub fn review_with_origins(
    input: &Value,
    views: &[Value],
    resolve: impl Fn(&Digest) -> Origin,
) -> Option<Value> {
    let mut materials = BTreeSet::new();
    let mut originals = BTreeSet::new();
    let mut derived = BTreeSet::new();
    let mut outputs = BTreeMap::new();
    let mut used = BTreeMap::new();
    for branch in views {
        let result = review_view(branch)?;
        let source = &branch["source"];
        // Include the packet and its report as well as the raw artifacts.
        // Repackaging requires the resolver even when no identifier matches.
        materials.extend([
            manifest_id(source),
            manifest_id(branch),
            manifest_id(&result),
        ]);
        for key in ["pin", "raw", "calibration"] {
            materials.insert(hash(&source[key])?);
        }
        originals.insert(hash(&source["raw"])?);
        for item in source["streams"].as_object()?.values() {
            let capture = hash(&item["capture"])?;
            materials.extend([manifest_id(item), capture]);
            originals.insert(capture);
        }
        let mut until = time(&source["until_ns"])?;
        for step in branch["steps"].as_array()? {
            let id = manifest_id(step);
            let output = hash(&step["output"])?;
            derived.extend([id, output]);
            if outputs
                .insert(output, id)
                .is_some_and(|previous| previous != id)
            {
                return None;
            }
            materials.extend([
                id,
                output,
                hash(&step["method"])?,
                manifest_id(&step["relative"]),
                hash(&step["relative"]["on"])?,
                manifest_id(&step["removed"]),
            ]);
            let proof = &step["relative"]["proof"];
            if !proof.is_null() {
                materials.insert(hash(proof)?);
            }
            until = time(&step["until_ns"])?;
        }
        let record = Used {
            source,
            at: time(&branch["now_ns"])?,
            until,
            matched: grade(&result["match"])?,
        };
        if used.insert(hash(&result["tip"])?, record).is_some() {
            return None;
        }
    }
    // A second branch cannot reset a derived artifact to a raw acquisition.
    // Check after indexing all branches so archive order cannot hide reuse.
    if !derived.is_disjoint(&originals) {
        return None;
    }
    review_checked(input, &|id, fact| {
        if materials.contains(id) {
            return Fail;
        }
        match resolve(id) {
            Origin::Independent => Pass,
            Origin::Unknown => Unknown,
            Origin::Matches(tips) if tips.is_empty() => Unknown,
            Origin::Matches(tips) => {
                let Some(fact) = fact else {
                    return Fail;
                };
                tips.iter().fold(Pass, |grade, tip| {
                    grade.and(
                        used.get(tip)
                            .map_or(Unknown, |branch| branch.check(&input["request"], fact)),
                    )
                })
            }
        }
    })
}
