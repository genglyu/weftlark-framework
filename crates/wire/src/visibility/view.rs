//! A matching copy only loses data. Indices always refer to the original
//! stream, independent of how many earlier steps removed points.
use super::{scope, valid};
use crate::lock::{fields, hex, manifest_id};
use crate::parse::{grade, grade_name, parse, time, token};
use crate::usage::hash;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Grade::{self, Fail, Pass, Unknown};
use weftlark::visibility::{DataUse, Purpose};
use weftlark::{Digest, Id};

#[derive(Default)]
struct Stream {
    original: u64,
    removed: BTreeSet<u64>,
}

impl Stream {
    fn remove(&mut self, indices: &Value) -> Option<u64> {
        let list = indices.as_array()?;
        let mut previous = None;
        for item in list {
            let i = item.as_u64()?;
            if i >= self.original
                || previous.is_some_and(|prev| i <= prev)
                || !self.removed.insert(i)
            {
                return None;
            }
            previous = Some(i);
        }
        Some(list.len() as u64)
    }
}

struct Branch<'a> {
    root: Digest,
    tip: Digest,
    upper: u64,
    until: u64,
    streams: BTreeMap<&'a str, Stream>,
    remaining: u64,
    identities: BTreeSet<Digest>,
    proofs: BTreeSet<Digest>,
    matched: Grade,
}

impl<'a> Branch<'a> {
    fn start(source: &'a Value) -> Option<Self> {
        if !fields(
            source,
            &[
                "world",
                "run",
                "clock",
                "clock_epoch",
                "observer",
                "subject",
                "pin",
                "frame",
                "calibration",
                "raw",
                "lower_ns",
                "upper_ns",
                "until_ns",
                "streams",
            ],
        ) || !scope(source)
            || !token(&source["observer"])
            || !token(&source["subject"])
            || !token(&source["frame"])
            || source["observer"] == source["subject"]
        {
            return None;
        }
        let upper = time(&source["upper_ns"])?;
        let until = time(&source["until_ns"])?;
        if time(&source["lower_ns"])? > upper || upper >= until {
            return None;
        }
        let root = manifest_id(source);
        let mut identities = BTreeSet::from([root]);
        for key in ["pin", "calibration", "raw"] {
            if !identities.insert(hash(&source[key])?) {
                return None;
            }
        }
        let mut streams = BTreeMap::new();
        let mut remaining = 0u64;
        for (tag, item) in source["streams"].as_object()? {
            if !Id::is_token(tag)
                || !fields(item, &["capture", "count"])
                || !identities.insert(hash(&item["capture"])?)
            {
                return None;
            }
            let original = item["count"].as_u64()?;
            remaining = remaining.checked_add(original)?;
            streams.insert(
                tag.as_str(),
                Stream {
                    original,
                    ..Stream::default()
                },
            );
        }
        if streams.is_empty() {
            return None;
        }
        Some(Self {
            root,
            tip: root,
            upper,
            until,
            streams,
            remaining,
            identities,
            proofs: BTreeSet::new(),
            matched: Pass,
        })
    }

    fn append(&mut self, step: &Value) -> Option<Value> {
        if !fields(
            step,
            &[
                "parent", "output", "method", "relative", "until_ns", "removed",
            ],
        ) || hash(&step["parent"])? != self.tip
        {
            return None;
        }
        let until = time(&step["until_ns"])?;
        if until <= self.upper || until > self.until {
            return None;
        }
        self.until = until;
        let method = hash(&step["method"])?;
        let output = hash(&step["output"])?;
        let relative = &step["relative"];
        if !fields(relative, &["on", "state", "proof"]) {
            return None;
        }
        self.identities.insert(method);
        let mut result = grade(&relative["state"])?.and(valid(hash(&relative["on"])? == self.root));
        if self.proofs.contains(&method) {
            result = Fail;
        }
        if relative["proof"].is_null() {
            result = result.and(Unknown);
        } else {
            let proof = hash(&relative["proof"])?;
            result = result.and(valid(!self.identities.contains(&proof)));
            self.proofs.insert(proof);
        }
        if self.proofs.contains(&output) || !self.identities.insert(output) {
            return None;
        }
        self.matched = self.matched.and(result);
        let removed = step["removed"].as_object()?;
        if removed.len() != self.streams.len() {
            return None;
        }
        let before = self.remaining;
        for (tag, stream) in &mut self.streams {
            let count = stream.remove(removed.get(*tag)?)?;
            self.remaining = self.remaining.checked_sub(count)?;
        }
        self.tip = manifest_id(step);
        self.identities.insert(self.tip);
        Some(
            json!({"tip":hex(&self.tip),"before":before,"removed":before-self.remaining,
            "after":self.remaining}),
        )
    }
}

/// Review one branch. The archive retains its original and all other
/// branches independently, including after an invalid derivation.
pub fn review_view(input: &Value) -> Option<Value> {
    if !fields(input, &["source", "steps", "now_ns"]) {
        return None;
    }
    let now = time(&input["now_ns"])?;
    let mut branch = Branch::start(&input["source"])?;
    let original = branch.remaining;
    let mut history = Vec::new();
    for step in input["steps"].as_array()? {
        history.push(branch.append(step)?);
    }
    if now < branch.upper || now >= branch.until || branch.remaining == 0 {
        branch.matched = branch.matched.and(Unknown);
    }
    let policy = DataUse::new(!history.is_empty(), branch.matched);
    let mut allowed = Vec::new();
    let mut forbidden = Vec::new();
    for (name, purpose) in [
        ("clearance", Purpose::Clearance),
        ("hazard_input", Purpose::HazardInput),
        ("receiver_pose", Purpose::ReceiverPose),
        ("static_match", Purpose::StaticMatch),
    ] {
        if policy.permits(purpose) {
            allowed.push(name);
        } else {
            forbidden.push(name);
        }
    }
    let mut streams = BTreeMap::new();
    for (tag, stream) in branch.streams {
        let remaining = stream.original - stream.removed.len() as u64;
        streams.insert(
            tag,
            json!({"original":stream.original,"remaining":remaining}),
        );
    }
    Some(
        json!({"error":null,"root":hex(&branch.root),"tip":hex(&branch.tip),
        "original":original,"remaining":branch.remaining,"streams":streams,"history":history,
        "match":grade_name(branch.matched),"allowed":allowed,"forbidden":forbidden}),
    )
}

/// Strict line decoder for the matching branch.
pub fn reply_view(line: &mut [u8]) -> Value {
    parse(line)
        .and_then(|v| review_view(&v))
        .unwrap_or_else(|| json!({"error":"invalid_view"}))
}
