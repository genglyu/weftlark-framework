//! Strict Use 1 review at the offline boundary. No writer or ability to arm devices.
use crate::Names;
use crate::lock::{digest, fields, manifest_id};
use crate::parse::{grade, parse, positive, time, token};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use weftlark::usage::{Actual, Attempt, Check, Decision, Fact, Requirement, Window};
use weftlark::{Digest, Grade, Id};

pub const VERSION: &str = "1";

fn hash(v: &Value) -> Option<Digest> {
    if !digest(v) {
        return None;
    }
    let mut bytes = [0; 32];
    let s = v.as_str()?;
    for (i, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&s[2 * i..2 * i + 2], 16).ok()?;
    }
    Some(bytes)
}

fn optional<T>(v: &Value, f: fn(&Value) -> Option<T>) -> Option<Option<T>> {
    if v.is_null() {
        Some(None)
    } else {
        f(v).map(Some)
    }
}

fn intent(v: &Value, names: &mut Names) -> Option<(Window, Vec<Requirement>)> {
    if !fields(
        v,
        &[
            "use",
            "pin",
            "plan",
            "membership",
            "run",
            "member",
            "resource",
            "task",
            "generation",
            "seq",
            "action",
            "epoch",
            "clock",
            "clock_epoch",
            "accepted_ns",
            "expires_ns",
            "deadline_ns",
            "plan_until_ns",
            "tick_ns",
            "watch_ns",
            "requirements",
        ],
    ) || v["use"] != VERSION
        || !["run", "member", "resource", "task", "clock"]
            .iter()
            .all(|k| token(&v[k]))
        || !["generation", "seq", "epoch", "clock_epoch"]
            .iter()
            .all(|k| positive(&v[k]))
        || !["pin", "plan", "action"].iter().all(|k| digest(&v[k]))
        || !(v["membership"].is_null() || digest(&v["membership"]))
    {
        return None;
    }
    let window = Window {
        intent: manifest_id(v),
        accepted_ns: time(&v["accepted_ns"])?,
        expires_ns: time(&v["expires_ns"])?,
        deadline_ns: time(&v["deadline_ns"])?,
        plan_until_ns: time(&v["plan_until_ns"])?,
        tick_ns: time(&v["tick_ns"])?,
        watch_ns: time(&v["watch_ns"])?,
    };
    let mut rules = Vec::new();
    let req = v["requirements"]
        .as_object()?
        .iter()
        .collect::<BTreeMap<_, _>>();
    for (name, r) in req {
        if !fields(
            r,
            &["phase", "source", "clock", "epoch", "mapping", "ttl_ns"],
        ) || !token(&r["source"])
            || !token(&r["clock"])
            || !positive(&r["epoch"])
        {
            return None;
        }
        let continuous = match r["phase"].as_str()? {
            "entry" => false,
            "continuous" => true,
            _ => return None,
        };
        rules.push(Requirement::new(
            names.intern(name).ok()?,
            continuous,
            hash(&r["mapping"])?,
            time(&r["ttl_ns"])?,
        ));
    }
    Some((window, rules))
}

fn fact(v: &Value) -> Option<Fact> {
    if !fields(
        v,
        &[
            "sample",
            "evidence",
            "mapping",
            "lower_ns",
            "upper_ns",
            "arrived_ns",
            "until_ns",
            "state",
        ],
    ) || !positive(&v["sample"])
    {
        return None;
    }
    let mapping = optional(&v["mapping"], hash)?;
    let (lower_ns, upper_ns) = match mapping {
        None if v["lower_ns"].is_null() && v["upper_ns"].is_null() => (0, 0),
        Some(_) => (time(&v["lower_ns"])?, time(&v["upper_ns"])?),
        _ => return None,
    };
    Some(Fact {
        sample: v["sample"].as_u64()? as u32,
        evidence: hash(&v["evidence"])?,
        mapping,
        lower_ns,
        upper_ns,
        arrived_ns: time(&v["arrived_ns"])?,
        until_ns: time(&v["until_ns"])?,
        state: grade(&v["state"])?,
    })
}

fn actual(v: &Value) -> Option<Actual> {
    if !fields(v, &["intent", "proof", "written", "at_ns", "intact"]) || !digest(&v["proof"]) {
        return None;
    }
    Some(Actual {
        intent: hash(&v["intent"])?,
        written: v["written"].as_bool()?,
        at_ns: optional(&v["at_ns"], time)?,
        intact: grade(&v["intact"])?,
    })
}

fn read_check(
    v: &Value,
    names: &mut Names,
    req: &Value,
    first: bool,
) -> Option<(Check, BTreeMap<Id, Fact>)> {
    if !fields(v, &["at_ns", "current", "authority", "bound_ns", "facts"]) {
        return None;
    }
    let mut facts = BTreeMap::new();
    for (key, f) in v["facts"].as_object()? {
        if req[key].is_null() || (!first && req[key]["phase"] != "continuous") {
            return None;
        }
        facts.insert(names.intern(key).ok()?, fact(f)?);
    }
    let check = Check {
        at_ns: time(&v["at_ns"])?,
        current: optional(&v["current"], hash)?,
        authority: grade(&v["authority"])?,
        bound_ns: optional(&v["bound_ns"], time)?,
    };
    Some((check, facts))
}

fn decision(d: Decision, names: &Names) -> Value {
    let verdict = match d.verdict {
        Grade::Pass => "pass",
        Grade::Fail => "fail",
        Grade::Unknown => "unknown",
    };
    json!({"open":d.open,"verdict":verdict,"reason":d.reason,
        "condition":d.condition.as_ref().and_then(|name|names.resolve(name)),
        "next_ns":d.next_ns.map(|t|t.to_string())})
}

/// Review a strictly decoded history. `None` denotes an invalid record.
pub fn review(input: &Value) -> Option<Value> {
    if !fields(input, &["intent", "first", "actual", "watch"]) {
        return None;
    }
    let mut names = Names::default();
    let (window, mut rules) = intent(&input["intent"], &mut names)?;
    let mut attempt = Attempt::new(window, &mut rules)?;
    let req = &input["intent"]["requirements"];
    let (check, facts) = read_check(&input["first"], &mut names, req, true)?;
    let first = decision(attempt.first(check, |k| facts.get(&k).copied()), &names);
    let report = attempt.record(optional(&input["actual"], actual)?);
    let mut watch = Vec::new();
    for c in input["watch"].as_array()? {
        let (check, facts) = read_check(c, &mut names, req, false)?;
        watch.push(decision(
            attempt.watch(check, |k| facts.get(&k).copied()),
            &names,
        ));
    }
    Some(
        json!({"error":null,"first":first,"actual":{"state":report.state,"reason":report.reason},"watch":watch}),
    )
}

pub fn reply(line: &mut [u8]) -> Value {
    parse(line)
        .and_then(|v| review(&v))
        .unwrap_or_else(|| json!({"error":"invalid_use","first":null,"actual":null,"watch":null}))
}
