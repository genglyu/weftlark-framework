//! Sampling 1 single-record checks. The caller supplies the trusted current
//! intent ID and a fresh local time. A result has no control or verifier role.
use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{time, token};
use serde_json::Value;
use weftlark::{
    Grade,
    sampling::{Error, Frame, Reason, Status, Window},
};

pub const VERSION: &str = "1";
const INVALID: &str = "invalid_sampling";

fn grade(v: &Value) -> Option<Grade> {
    match v.as_str()? {
        "pass" => Some(Grade::Pass),
        "fail" => Some(Grade::Fail),
        "unknown" => Some(Grade::Unknown),
        _ => None,
    }
}

fn positive(v: &Value) -> bool {
    v.as_u64().is_some_and(|n| n > 0 && n <= u32::MAX as u64)
}

fn optional_time(v: &Value) -> Result<Option<u64>, &'static str> {
    if v.is_null() {
        Ok(None)
    } else {
        time(v).map(Some).ok_or(INVALID)
    }
}

fn intent(i: &Value) -> Result<Window, &'static str> {
    let e = &i["estimate"];
    if !fields(
        i,
        &[
            "sampling",
            "pin",
            "run",
            "task",
            "generation",
            "opportunity",
            "stream",
            "clock",
            "calibration",
            "opened_ns",
            "decide_by_ns",
            "effect_by_ns",
            "response_ns",
            "ttl_ns",
            "request",
            "reason",
            "help",
            "estimate",
        ],
    ) || i["sampling"] != VERSION
        || !["run", "task", "stream", "opportunity", "clock", "reason"]
            .iter()
            .all(|&k| token(&i[k]))
        || !positive(&i["generation"])
        || !(i["help"].is_null() || positive(&i["help"]))
        || !digest(&i["pin"])
        || !digest(&i["calibration"])
        || !i["request"].is_boolean()
        || !fields(e, &["quality", "arrival", "useful", "risks"])
        || !["quality", "arrival", "useful"]
            .iter()
            .all(|&k| grade(&e[k]).is_some())
        || !(e["risks"].is_null() || digest(&e["risks"]))
    {
        return Err(INVALID);
    }
    Ok(Window {
        opened_ns: time(&i["opened_ns"]).ok_or(INVALID)?,
        decide_by_ns: time(&i["decide_by_ns"]).ok_or(INVALID)?,
        effect_by_ns: time(&i["effect_by_ns"]).ok_or(INVALID)?,
        response_ns: time(&i["response_ns"]).ok_or(INVALID)?,
        ttl_ns: time(&i["ttl_ns"]).ok_or(INVALID)?,
    })
}

fn frame(f: &Value) -> Result<Option<Frame>, &'static str> {
    if f.is_null() {
        return Ok(None);
    }
    if !fields(
        f,
        &[
            "intent",
            "id",
            "stream",
            "clock",
            "calibration",
            "sampled_ns",
            "error_ns",
            "arrived_ns",
            "ready_ns",
            "quality",
            "evidence",
        ],
    ) || !["id", "stream", "clock"].iter().all(|&k| token(&f[k]))
        || !["intent", "calibration", "evidence"]
            .iter()
            .all(|&k| digest(&f[k]))
    {
        return Err(INVALID);
    }
    Ok(Some(Frame {
        sampled_ns: time(&f["sampled_ns"]).ok_or(INVALID)?,
        error_ns: time(&f["error_ns"]).ok_or(INVALID)?,
        arrived_ns: optional_time(&f["arrived_ns"])?,
        ready_ns: optional_time(&f["ready_ns"])?,
        quality: grade(&f["quality"]).ok_or(INVALID)?,
    }))
}

#[derive(Debug, PartialEq, Eq)]
pub struct Decision {
    pub state: &'static str,
    pub reason: Option<&'static str>,
}

pub fn check(input: &Value) -> Result<Decision, &'static str> {
    let i = &input["intent"];
    let f = &input["frame"];
    if !fields(input, &["intent", "current", "now_ns", "frame", "used"])
        || !(input["current"].is_null() || digest(&input["current"]))
    {
        return Err(INVALID);
    }
    let now = time(&input["now_ns"]).ok_or(INVALID)?;
    let used = input["used"].as_bool().ok_or(INVALID)?;
    let w = intent(i)?;
    let acquired = frame(f)?;
    let requested = i["request"] == true;
    let key = hex(&manifest_id(i));
    if input["current"] != key {
        return Err("obsolete_intent");
    }
    let status = w.assess(requested, acquired, now);
    match status {
        Err(Error::InvalidTime) => return Err(INVALID),
        Err(Error::InvalidWindow) => return Err("invalid_window"),
        Err(Error::UnexpectedFrame) => return Err("unexpected_frame"),
        _ => {}
    }
    if acquired.is_some() {
        if f["intent"] != key {
            return Err("wrong_intent");
        }
        if ["clock", "stream", "calibration"]
            .iter()
            .any(|&k| f[k] != i[k])
        {
            return Err("wrong_source");
        }
    }
    let status = status.map_err(|_| "invalid_timeline")?;
    if used && status != Status::Available {
        return Err("ineligible_use");
    }
    let (state, reason) = match status {
        Status::Skipped => ("skipped", None),
        Status::Pending => ("pending", None),
        Status::Available if used => ("used", None),
        Status::Available => ("available", None),
        Status::Fallback(r) => (
            "fallback",
            Some(match r {
                Reason::DecisionLate => "decision_late",
                Reason::EffectLate => "effect_late",
                Reason::Stale => "stale",
                Reason::Missing => "missing",
                Reason::NotReady => "not_ready",
                Reason::Quality => "quality",
            }),
        ),
    };
    Ok(Decision { state, reason })
}
