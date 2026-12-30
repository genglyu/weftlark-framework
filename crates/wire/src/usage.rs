//! Strict Use 1 and Use 2 reviews. Choose the expected profile before
//! reading any data. No writer or ability to arm devices.
use crate::Names;
use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, parse, positive, time, token};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use weftlark::usage::{
    Actual, Attempt, Check, Coverage, Decision, Fact, Guard, GuardBasis, GuardEvidence, GuardMode,
    GuardedAttempt, Requirement, Window,
};
use weftlark::{Digest, Grade, Id};

mod starts;
pub(crate) use starts::check_starts;
pub use starts::{candidate_id, reply_starts, review_starts};

pub const VERSION: &str = "1";
pub const GUARDED_VERSION: &str = "2";

/// Link one guard to the entire approved intent using the original wire key.
/// Authentication and verifying the evidence referred to by `proof` are
/// responsibilities of the platform, not properties of this identifier.
pub fn guard_seal(intent: &Digest, name: &str) -> Digest {
    manifest_id(&json!({"guard":name,"intent":hex(intent)}))
}

pub(crate) fn hash(v: &Value) -> Option<Digest> {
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

pub(crate) struct Installation {
    pub(crate) window: Window,
    pub(crate) rules: Vec<Requirement>,
    pub(crate) guards: Vec<Guard>,
}

pub(crate) fn intent(v: &Value, names: &mut Names, version: &str) -> Option<Installation> {
    let mut keys = vec![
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
    ];
    if version == GUARDED_VERSION {
        keys.push("guards");
    }
    if !fields(v, &keys)
        || v["use"] != version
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
    let mut guards = Vec::new();
    if version == GUARDED_VERSION {
        // Sort by original names, before long names are replaced with handles.
        let installed = v["guards"].as_object()?.iter().collect::<BTreeMap<_, _>>();
        for (name, g) in installed {
            if !fields(g, &["source", "contract", "since_ns", "mode"])
                || !token(&g["source"])
                || !digest(&g["contract"])
            {
                return None;
            }
            guards.push(Guard {
                name: names.intern(name).ok()?,
                intent: window.intent,
                seal: guard_seal(&window.intent, name),
                since_ns: time(&g["since_ns"])?,
                mode: match g["mode"].as_str()? {
                    "atomic" => GuardMode::Atomic,
                    "interlock" => GuardMode::Interlock,
                    "invariant" => GuardMode::Invariant,
                    _ => return None,
                },
            });
        }
    }
    Some(Installation {
        window,
        rules,
        guards,
    })
}

fn observation(v: &Value) -> Option<GuardEvidence> {
    if !fields(
        v,
        &[
            "seal",
            "proof",
            "basis",
            "from_ns",
            "through_ns",
            "intact",
            "protected_until_ns",
        ],
    ) || !digest(&v["proof"])
    {
        return None;
    }
    Some(GuardEvidence {
        basis: match v["basis"].as_str()? {
            "monitor" => GuardBasis::Monitor,
            "directory" => GuardBasis::Directory,
            _ => return None,
        },
        coverage: Coverage {
            seal: hash(&v["seal"])?,
            from_ns: time(&v["from_ns"])?,
            through_ns: time(&v["through_ns"])?,
            intact: grade(&v["intact"])?,
        },
        protected_until_ns: optional(&v["protected_until_ns"], time)?,
    })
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

struct Inputs {
    check: Check,
    facts: BTreeMap<Id, Fact>,
    coverage: BTreeMap<Id, GuardEvidence>,
}

fn read_check(v: &Value, names: &mut Names, intent: &Value, first: bool) -> Option<Inputs> {
    let guarded = intent["use"] == GUARDED_VERSION;
    let keys = [
        "at_ns",
        "current",
        "authority",
        "bound_ns",
        "facts",
        "coverage",
    ];
    if !fields(v, if guarded { &keys } else { &keys[..5] }) {
        return None;
    }
    let req = &intent["requirements"];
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
    let mut coverage = BTreeMap::new();
    if guarded {
        for (name, report) in v["coverage"].as_object()? {
            if intent["guards"][name].is_null() {
                return None;
            }
            coverage.insert(names.intern(name).ok()?, observation(report)?);
        }
    }
    Some(Inputs {
        check,
        facts,
        coverage,
    })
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

enum Candidate<'a> {
    Basic(Attempt<'a>),
    Guarded(GuardedAttempt<'a>),
}

impl Candidate<'_> {
    fn decide(&mut self, input: Inputs, first: bool) -> Decision {
        let facts = |k| input.facts.get(&k).copied();
        let guards = |k| input.coverage.get(&k).copied();
        match self {
            Self::Basic(a) if first => a.first(input.check, facts),
            Self::Basic(a) => a.watch(input.check, facts),
            Self::Guarded(a) if first => a.first(input.check, guards, facts),
            Self::Guarded(a) => a.watch(input.check, guards, facts),
        }
    }
}

fn evaluate(input: &Value, version: &str) -> Option<Value> {
    if !fields(input, &["intent", "first", "actual", "watch"]) {
        return None;
    }
    let mut names = Names::default();
    let record = &input["intent"];
    let Installation {
        window,
        mut rules,
        guards,
    } = intent(record, &mut names, version)?;
    let mut attempt = match version {
        VERSION => Candidate::Basic(Attempt::new(window, &mut rules)?),
        GUARDED_VERSION => Candidate::Guarded(GuardedAttempt::new(window, &mut rules, &guards)?),
        _ => return None,
    };
    let observed = read_check(&input["first"], &mut names, record, true)?;
    let first = decision(attempt.decide(observed, true), &names);
    let event = optional(&input["actual"], actual)?;
    let report = match &mut attempt {
        Candidate::Basic(a) => a.record(event),
        Candidate::Guarded(a) => a.record(event),
    };
    let mut watch = Vec::new();
    for c in input["watch"].as_array()? {
        let observed = read_check(c, &mut names, record, false)?;
        watch.push(decision(attempt.decide(observed, false), &names));
    }
    Some(
        json!({"error":null,"first":first,"actual":{"state":report.state,"reason":report.reason},"watch":watch}),
    )
}

/// Review a strictly decoded Use 1 history. `None` denotes an invalid record.
pub fn review(input: &Value) -> Option<Value> {
    evaluate(input, VERSION)
}

/// Review a strictly decoded Use 2 history. Use 1 inputs cannot satisfy it.
pub fn review_v2(input: &Value) -> Option<Value> {
    evaluate(input, GUARDED_VERSION)
}

fn invalid() -> Value {
    json!({"error":"invalid_use","first":null,"actual":null,"watch":null})
}

/// Strict JSON entry point for Use 1.
pub fn reply(line: &mut [u8]) -> Value {
    parse(line).and_then(|v| review(&v)).unwrap_or_else(invalid)
}

/// Strict JSON entry point for Use 2. Does not fall back to Use 1.
pub fn reply_v2(line: &mut [u8]) -> Value {
    parse(line)
        .and_then(|v| review_v2(&v))
        .unwrap_or_else(invalid)
}
