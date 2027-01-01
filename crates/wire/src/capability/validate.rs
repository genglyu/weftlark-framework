//! Validate the whole inventory, even rows unreachable from today's goal.
use super::{Failure, VERSION};
use crate::lock::{digest, fields};
use crate::parse::{grade, positive, time, token};
use serde_json::Value;
use weftlark::Id;

const KINDS: [&str; 6] = [
    "actuator", "adapter", "behavior", "memory", "sensor", "service",
];
pub(super) const PORT: [&str; 8] = [
    "interface",
    "revision",
    "mode",
    "frame",
    "unit",
    "result",
    "on_loss",
    "schema",
];

fn tokens(v: &Value) -> bool {
    v.as_array()
        .is_some_and(|a| a.iter().all(token) && a.windows(2).all(|w| w[0].as_str() < w[1].as_str()))
}

fn map(v: &Value, test: fn(&Value) -> bool) -> bool {
    v.as_object()
        .is_some_and(|m| m.iter().all(|(k, v)| Id::is_token(k) && test(v)))
}

fn interval(v: &Value) -> bool {
    let Some([unit, lo, hi]) = v.as_array().map(Vec::as_slice) else {
        return false;
    };
    match (lo.as_i64(), hi.as_i64()) {
        (Some(a), Some(b)) => token(unit) && a >= i32::MIN as i64 && a <= b && b <= i32::MAX as i64,
        _ => false,
    }
}

fn endpoint(v: &Value) -> bool {
    let p = &v["port"];
    fields(p, &PORT)
        && PORT[..7].iter().all(|k| token(&p[*k]))
        && digest(&p["schema"])
        && time(&v["period_ns"]).is_some_and(|t| t > 0)
}

pub(super) fn need(v: &Value) -> bool {
    fields(v, &["port", "kinds", "period_ns", "within_ns", "limits"])
        && endpoint(v)
        && tokens(&v["kinds"])
        && v["kinds"].as_array().is_some_and(|k| {
            !k.is_empty() && k.iter().all(|v| KINDS.contains(&v.as_str().unwrap()))
        })
        && time(&v["within_ns"]).is_some()
        && map(&v["limits"], interval)
}

pub(crate) fn offer(v: &Value) -> bool {
    if !(fields(
        v,
        &[
            "kind",
            "port",
            "entry",
            "implementation",
            "calibration",
            "selection",
            "period_ns",
            "delay_ns",
            "rated",
            "resources",
            "requires",
        ],
    ) && endpoint(v)
        && token(&v["entry"])
        && digest(&v["implementation"])
        && (v["calibration"].is_null() || digest(&v["calibration"]))
        && time(&v["delay_ns"]).is_some()
        && map(&v["rated"], interval)
        && tokens(&v["resources"])
        && map(&v["requires"], need))
    {
        return false;
    }
    let leaf = v["requires"].as_object().unwrap().is_empty();
    let claimed = !v["resources"].as_array().unwrap().is_empty();
    let calibrated = !v["calibration"].is_null();
    if v["kind"] == "memory" {
        return digest(&v["selection"]);
    }
    v["selection"].is_null()
        && match v["kind"].as_str() {
            Some("sensor") => leaf && calibrated,
            Some("actuator") => leaf && calibrated && claimed,
            Some("adapter") => !leaf,
            Some("behavior" | "service") => true,
            _ => false,
        }
}

fn check(v: &Value) -> bool {
    fields(
        v,
        &[
            "scope",
            "offer",
            "selection",
            "from_ns",
            "until_ns",
            "status",
            "evidence",
            "available",
        ],
    ) && digest(&v["scope"])
        && digest(&v["offer"])
        && digest(&v["evidence"])
        && (v["selection"].is_null() || digest(&v["selection"]))
        && grade(&v["status"]).is_some()
        && matches!((time(&v["from_ns"]), time(&v["until_ns"])), (Some(a), Some(b)) if a < b)
        && map(&v["available"], interval)
}

pub(super) fn snapshot(v: &Value) -> Result<(), Failure> {
    if v["capability"]
        .as_str()
        .is_some_and(|version| version != VERSION)
    {
        return Err(Failure::Unsupported);
    }
    let s = &v["scope"];
    let ok = fields(
        v,
        &[
            "capability",
            "scope",
            "at_ns",
            "goal",
            "offers",
            "checks",
            "busy",
            "budget",
        ],
    ) && v["capability"] == VERSION
        && fields(s, &["world", "host", "clock", "epoch", "context"])
        && matches!(s["world"].as_str(), Some("simulation" | "physical"))
        && token(&s["host"])
        && token(&s["clock"])
        && positive(&s["epoch"])
        && digest(&s["context"])
        && time(&v["at_ns"]).is_some()
        && need(&v["goal"])
        && tokens(&v["busy"])
        && positive(&v["budget"])
        && map(&v["offers"], offer)
        && map(&v["checks"], check)
        && v["checks"]
            .as_object()
            .unwrap()
            .keys()
            .all(|id| !v["offers"][id].is_null());
    if ok { Ok(()) } else { Err(Failure::Invalid) }
}
