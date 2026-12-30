//! Validate the complete application record before projecting any claim.
use crate::lock::{digest, fields};
use crate::parse::{time, token};
use serde_json::Value;
use std::collections::BTreeSet;

pub(super) const SLOTS: [&str; 4] = ["anchor", "local", "relative", "witness"];

pub(super) fn ordered(v: &Value, item: fn(&Value) -> bool) -> bool {
    v.as_array()
        .is_some_and(|a| a.iter().all(item) && a.windows(2).all(|p| p[0].as_str() < p[1].as_str()))
}

fn origins(v: &Value) -> bool {
    let populated = |items: &Value, item: fn(&Value) -> bool| {
        items.as_array().is_some_and(|a| !a.is_empty()) && ordered(items, item)
    };
    let roots = &v["roots"];
    populated(&v["raw"], digest) && (roots.is_null() || populated(roots, token))
}

fn distinct(v: &Value, keys: &[&str]) -> bool {
    keys.iter().all(|k| token(&v[*k]))
        && keys
            .iter()
            .map(|k| v[*k].as_str())
            .collect::<BTreeSet<_>>()
            .len()
            == keys.len()
}

pub(super) fn question(q: &Value) -> bool {
    fields(
        q,
        &[
            "pin",
            "target",
            "observer",
            "marker",
            "witness",
            "frame",
            "alignment",
            "independence",
            "from_ns",
            "at_ns",
            "until_ns",
            "providers",
            "before",
            "raw",
            "roots",
        ],
    ) && digest(&q["pin"])
        && token(&q["frame"])
        && distinct(q, &["target", "observer", "marker", "witness"])
        && fields(&q["providers"], &SLOTS)
        && distinct(&q["providers"], &SLOTS)
        && ["alignment", "independence"]
            .iter()
            .all(|k| q[*k].is_null() || digest(&q[*k]))
        && ["from_ns", "at_ns", "until_ns"]
            .iter()
            .all(|k| time(&q[*k]).is_some())
        && ordered(&q["before"], token)
        && origins(q)
}

fn pairs(v: &Value) -> bool {
    let Some(rows) = v.as_array() else {
        return false;
    };
    let mut last = None;
    for row in rows {
        if !row
            .as_array()
            .is_some_and(|a| a.len() == 2 && a.iter().all(token))
        {
            return false;
        }
        let pair = (row[0].as_str(), row[1].as_str());
        if last.is_some_and(|p| p >= pair) {
            return false;
        }
        last = Some(pair);
    }
    true
}

pub(super) fn delivery(d: &Value) -> bool {
    let f = &d["fact"];
    fields(d, &["via", "received_ns", "fact"])
        && token(&d["via"])
        && time(&d["received_ns"]).is_some()
        && fields(
            f,
            &[
                "question",
                "predicate",
                "provider",
                "observer",
                "observed",
                "applies_to",
                "support",
                "raw",
                "roots",
                "sampled_ns",
                "latest_ns",
                "until_ns",
            ],
        )
        && digest(&f["question"])
        && ["provider", "observer", "observed", "applies_to"]
            .iter()
            .all(|k| token(&f[*k]))
        && ["sampled_ns", "latest_ns", "until_ns"]
            .iter()
            .all(|k| time(&f[*k]).is_some())
        && origins(f)
        && match f["predicate"].as_str() {
            Some("anchor" | "witness") => ordered(&f["support"], token),
            Some("relative") => pairs(&f["support"]),
            _ => false,
        }
}
