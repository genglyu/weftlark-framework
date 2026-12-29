//! Transition 1 trace decoder. The receiver supplies local facts, not the advisor.
use crate::Names;
use crate::lock::{digest, fields, manifest_id};
use crate::parse::{grade, positive, time, token};
use serde_json::{Value, json};
use weftlark::{
    Digest, Key, Phase,
    transition::{
        Await, Decision, Delay, Dispatch, Error, Findings, Frame, Hazard, Inspection, Intent,
        Reply, Window,
    },
};

pub const VERSION: &str = "1";

fn hash(v: &Value) -> Option<Digest> {
    if !digest(v) {
        return None;
    }
    let s = v.as_str()?;
    let mut bytes = [0; 32];
    for (i, b) in bytes.iter_mut().enumerate() {
        *b = u8::from_str_radix(&s[i * 2..i * 2 + 2], 16).ok()?;
    }
    Some(bytes)
}

/// Decode a local question using the installation's token table. The loader
/// must still check the contract, modes, uniqueness and deployment scope.
pub fn intent(i: &Value, names: &mut Names) -> Option<Intent> {
    if !fields(
        i,
        &[
            "transition",
            "pin",
            "run",
            "resource",
            "clock",
            "task",
            "generation",
            "goal",
            "consult",
            "source",
            "target",
            "contract",
            "opened_ns",
            "until_ns",
            "limit_ns",
            "deadline_ns",
            "tick_ns",
            "ttl_ns",
            "review_ns",
            "transfer_ns",
            "recovery_ns",
        ],
    ) || i["transition"] != VERSION
        || !["run", "resource", "clock", "task", "goal", "consult"]
            .iter()
            .all(|&k| token(&i[k]))
        || !positive(&i["generation"])
        || !digest(&i["pin"])
        || !digest(&i["contract"])
    {
        return None;
    }
    let window = Window {
        opened_ns: time(&i["opened_ns"])?,
        until_ns: time(&i["until_ns"])?,
        limit_ns: time(&i["limit_ns"])?,
        deadline_ns: time(&i["deadline_ns"])?,
        tick_ns: time(&i["tick_ns"])?,
        ttl_ns: time(&i["ttl_ns"])?,
        review_ns: time(&i["review_ns"])?,
        transfer_ns: time(&i["transfer_ns"])?,
        recovery_ns: time(&i["recovery_ns"])?,
    };
    let mut name = |key: &str| names.intern(i[key].as_str()?).ok();
    Some(Intent {
        id: manifest_id(i),
        pin: hash(&i["pin"])?,
        run: name("run")?,
        key: Key {
            resource: name("resource")?,
            task: name("task")?,
            generation: i["generation"].as_u64()? as u32,
        },
        clock: name("clock")?,
        goal: name("goal")?,
        source: name("source")?,
        target: name("target")?,
        window,
    })
}

fn frame(f: &Value) -> Option<Frame> {
    if !fields(
        f,
        &[
            "sample",
            "sampled_ns",
            "error_ns",
            "clear",
            "evidence",
            "recovery",
            "maintain",
            "entry",
            "path",
            "release",
        ],
    ) || !positive(&f["sample"])
    {
        return None;
    }
    Some(Frame {
        sample: f["sample"].as_u64()? as u32,
        sampled_ns: time(&f["sampled_ns"])?,
        error_ns: time(&f["error_ns"])?,
        clear: f["clear"].as_bool()?,
        findings: Findings {
            recovery: grade(&f["recovery"])?,
            maintain: grade(&f["maintain"])?,
            entry: grade(&f["entry"])?,
            path: grade(&f["path"])?,
            release: grade(&f["release"])?,
            evidence: hash(&f["evidence"])?,
        },
    })
}

fn reply(r: &Value) -> Option<Reply> {
    if !fields(r, &["intent", "arrived_ns", "recommend"]) {
        return None;
    }
    Some(Reply {
        intent: hash(&r["intent"])?,
        arrived_ns: time(&r["arrived_ns"])?,
        recommend: r["recommend"].as_bool()?,
    })
}

fn nullable<T>(v: &Value, parse: fn(&Value) -> Option<T>) -> Option<Option<T>> {
    if v.is_null() {
        Some(None)
    } else {
        parse(v).map(Some)
    }
}

pub fn inspection(i: &Value) -> Option<Inspection> {
    if !fields(i, &["now_ns", "current", "phase", "frame", "reply"]) {
        return None;
    }
    use Phase::*;
    Some(Inspection {
        now_ns: time(&i["now_ns"])?,
        current: nullable(&i["current"], hash)?,
        phase: [Idle, Running, Waiting, Review, Retiring, Closed]
            .into_iter()
            .find(|p| i["phase"] == p.as_str())?,
        reply: nullable(&i["reply"], reply)?,
        frame: nullable(&i["frame"], frame)?,
    })
}

fn progress(v: &Value) -> Option<(Dispatch, Inspection)> {
    let d = &v["write"];
    if !fields(v, &["write", "check"])
        || !fields(d, &["seq", "starts_ns", "ends_ns"])
        || !positive(&d["seq"])
    {
        return None;
    }
    Some((
        Dispatch {
            seq: d["seq"].as_u64()? as u32,
            starts_ns: time(&d["starts_ns"])?,
            ends_ns: time(&d["ends_ns"])?,
        },
        inspection(&v["check"])?,
    ))
}

pub fn encode(d: Decision) -> Value {
    use Delay::*;
    use Hazard::*;
    let (state, reason) = match d {
        Decision::Inactive => ("inactive", Some("authority")),
        Decision::Offer => ("offer", None),
        Decision::Admit => ("admit", Some("observed")),
        Decision::Advance(why) => (
            "advance",
            Some(match why {
                Await::Effect => "await_effect",
                Await::Entry => "await_entry",
                Await::Release => "await_release",
            }),
        ),
        Decision::Keep(why) => (
            "keep",
            Some(match why {
                Pending => "pending",
                Reobserve => "reobserve",
                Entry => "entry",
                Path => "path",
                Release => "release",
            }),
        ),
        Decision::Protect(why) => (
            "protect",
            Some(match why {
                MonitorGap => "monitor_gap",
                ReserveLost => "reserve_lost",
                Expired => "expired",
                Declined => "declined",
                Missing => "missing",
                Stale => "stale",
                Blocked => "blocked",
                NoRecovery => "no_recovery",
                TransferLate => "transfer_late",
                CannotMaintain => "cannot_maintain",
                LastReview => "last_review",
                InFlight => "in_flight",
                TransferTimeout => "transfer_timeout",
                PathLost => "path_lost",
            }),
        ),
    };
    json!({"state":state,"reason":reason})
}

pub fn error(error: Error) -> &'static str {
    use Error::*;
    match error {
        InvalidTransition => "invalid_transition",
        InvalidWindow => "invalid_window",
        ClosedTransition => "closed_transition",
        ClockRegression => "clock_regression",
        ObsoleteConsult => "obsolete_consult",
        WrongConsult => "wrong_consult",
        DuplicateReply => "duplicate_reply",
        InvalidArrival => "invalid_arrival",
        InvalidTimeline => "invalid_timeline",
        SampleOrder => "sample_order",
        InvalidDispatch => "invalid_dispatch",
    }
}

/// Validate structure across the complete trace before evaluating its history.
pub fn check(input: &Value) -> Result<Vec<Value>, Error> {
    use Error::InvalidTransition;
    let follow = if fields(input, &["intent", "checks", "transfer"]) {
        input["transfer"]
            .as_array()
            .filter(|v| !v.is_empty())
            .ok_or(InvalidTransition)?
            .iter()
            .map(progress)
            .collect::<Option<Vec<_>>>()
            .ok_or(InvalidTransition)?
    } else if fields(input, &["intent", "checks"]) {
        Vec::new()
    } else {
        return Err(InvalidTransition);
    };
    let q = intent(&input["intent"], &mut Names::default()).ok_or(InvalidTransition)?;
    let checks = input["checks"]
        .as_array()
        .filter(|s| !s.is_empty())
        .ok_or(InvalidTransition)?;
    let inspections = checks
        .iter()
        .map(inspection)
        .collect::<Option<Vec<_>>>()
        .ok_or(InvalidTransition)?;
    let mut consult = q.window.open(q.id, q.source, q.target)?;
    let mut results = Vec::new();
    for input in inspections {
        results.push(encode(consult.inspect(input)?));
    }
    for (write, input) in follow {
        results.push(encode(consult.follow(write, input)?));
    }
    Ok(results)
}
