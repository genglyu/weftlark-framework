//! Bind a pre-action prediction to an actual dispatch and a later measurement.
//! The offline wire checker cannot authenticate the log or advance a clock.
use crate::lock::{digest, fields, hex, manifest_id};
use crate::parse::{grade, positive, time, token};
use serde_json::Value;
use std::collections::BTreeSet;
use weftlark::residual::{Band, Error, Frame, Reason, Receipt, Status, Window, valid};

pub const VERSION: &str = "1";
const INVALID: &str = "invalid_residual";

fn need(test: bool) -> Result<(), &'static str> {
    test.then_some(()).ok_or(INVALID)
}
fn ns(v: &Value) -> Result<u64, &'static str> {
    time(v).ok_or(INVALID)
}
fn num(v: &Value) -> Result<i32, &'static str> {
    v.as_i64()
        .and_then(|x| i32::try_from(x).ok())
        .ok_or(INVALID)
}
fn owner(v: &Value) -> bool {
    digest(&v["pin"]) && token(&v["task"]) && positive(&v["generation"])
}
fn source(v: &Value) -> bool {
    token(&v["clock"]) && token(&v["stream"]) && digest(&v["calibration"])
}
fn same(a: &Value, b: &Value, keys: &[&str]) -> bool {
    keys.iter().all(|k| a[*k] == b[*k])
}
fn bands(v: &Value) -> Result<Vec<Band>, &'static str> {
    v.as_array()
        .ok_or(INVALID)?
        .iter()
        .map(|b| {
            need(
                fields(b, &["name", "unit", "low", "high"])
                    && token(&b["name"])
                    && token(&b["unit"]),
            )?;
            Ok(Band {
                low: num(&b["low"])?,
                high: num(&b["high"])?,
            })
        })
        .collect()
}
fn unique(v: &Value) -> bool {
    let mut names = BTreeSet::new();
    v.as_array()
        .is_some_and(|a| a.iter().all(|b| names.insert(b["name"].as_str())))
}

fn reason(r: Reason) -> &'static str {
    match r {
        Reason::NoWrite => "no_write",
        Reason::Unconfirmed => "unconfirmed",
        Reason::Missing => "missing",
        Reason::Late => "late",
        Reason::Timing => "timing",
        Reason::Quality => "quality",
        Reason::Overlap => "overlap",
    }
}

pub type Verdict = (&'static str, Option<&'static str>);

pub fn check(input: &Value) -> Result<Verdict, &'static str> {
    let (p, w, f) = (&input["prediction"], &input["write"], &input["frame"]);
    need(
        fields(
            input,
            &["prediction", "write", "frame", "current", "now_ns"],
        ) && (input["current"].is_null() || digest(&input["current"])),
    )?;
    let now = ns(&input["now_ns"])?;
    need(
        fields(
            p,
            &[
                "residual",
                "pin",
                "task",
                "generation",
                "seq",
                "action",
                "model",
                "basis",
                "clock",
                "stream",
                "calibration",
                "issued_ns",
                "at_ns",
                "ends_ns",
                "from_ns",
                "through_ns",
                "until_ns",
                "bands",
            ],
        ) && p["residual"] == VERSION
            && owner(p)
            && source(p)
            && positive(&p["seq"])
            && ["model", "basis", "action"].iter().all(|k| digest(&p[*k])),
    )?;
    let window = Window {
        issued_ns: ns(&p["issued_ns"])?,
        at_ns: ns(&p["at_ns"])?,
        ends_ns: ns(&p["ends_ns"])?,
        from_ns: ns(&p["from_ns"])?,
        through_ns: ns(&p["through_ns"])?,
        until_ns: ns(&p["until_ns"])?,
    };
    let expected = bands(&p["bands"])?;
    let write = if w.is_null() {
        None
    } else {
        need(
            fields(
                w,
                &[
                    "prediction",
                    "pin",
                    "task",
                    "generation",
                    "seq",
                    "action",
                    "at_ns",
                    "ends_ns",
                    "ack_ns",
                ],
            ) && owner(w)
                && positive(&w["seq"])
                && digest(&w["prediction"])
                && digest(&w["action"])
                && time(&w["at_ns"]).is_some()
                && time(&w["ends_ns"]).is_some(),
        )?;
        Some(Receipt {
            ack_ns: if w["ack_ns"].is_null() {
                None
            } else {
                Some(ns(&w["ack_ns"])?)
            },
        })
    };
    let measured = if f["bands"].is_null() {
        None
    } else {
        Some(bands(&f["bands"])?)
    };
    let frame = if f.is_null() {
        None
    } else {
        need(
            fields(
                f,
                &[
                    "pin",
                    "task",
                    "generation",
                    "after_seq",
                    "stream",
                    "clock",
                    "calibration",
                    "evidence",
                    "sampled_ns",
                    "error_ns",
                    "ready_ns",
                    "quality",
                    "bands",
                ],
            ) && owner(f)
                && source(f)
                && positive(&f["after_seq"])
                && digest(&f["evidence"])
                && grade(&f["quality"]).is_some()
                && (f["quality"] == "pass") == measured.is_some(),
        )?;
        Some(Frame {
            sampled_ns: ns(&f["sampled_ns"])?,
            error_ns: ns(&f["error_ns"])?,
            ready_ns: ns(&f["ready_ns"])?,
            bands: measured.as_deref(),
        })
    };
    if !valid(&expected)
        || !unique(&p["bands"])
        || measured
            .as_ref()
            .is_some_and(|b| !valid(b) || !unique(&f["bands"]))
    {
        return Err("invalid_bands");
    }
    if input["current"] != hex(&manifest_id(p)) {
        return Err("obsolete_prediction");
    }
    if !window.valid(now) {
        return Err("invalid_window");
    }
    if write.is_some()
        && (w["prediction"] != input["current"]
            || !same(
                w,
                p,
                &[
                    "pin",
                    "task",
                    "generation",
                    "seq",
                    "action",
                    "at_ns",
                    "ends_ns",
                ],
            ))
    {
        return Err("wrong_write");
    }
    if frame.is_some()
        && (write.is_none()
            || f["after_seq"] != p["seq"]
            || !same(
                f,
                p,
                &[
                    "pin",
                    "task",
                    "generation",
                    "clock",
                    "stream",
                    "calibration",
                ],
            ))
    {
        return Err("wrong_frame");
    }
    if measured.as_ref().is_some_and(|b| {
        b.len() != expected.len()
            || (0..b.len()).any(|i| !same(&p["bands"][i], &f["bands"][i], &["name", "unit"]))
    }) {
        return Err("wrong_channels");
    }
    match window.assess(&expected, write, frame, now) {
        Ok(Status::Consistent) => Ok(("consistent", None)),
        Ok(Status::Contradicted) => Ok(("contradicted", None)),
        Ok(Status::Pending(r)) => Ok(("pending", Some(reason(r)))),
        Ok(Status::Inconclusive(r)) => Ok(("inconclusive", Some(reason(r)))),
        Err(Error::InvalidTimeline) => Err("invalid_timeline"),
        Err(Error::InvalidWindow) => Err("invalid_window"),
        Err(Error::InvalidBands) => Err("invalid_bands"),
        Err(Error::WrongFrame) => Err("wrong_frame"),
        Err(Error::WrongChannels) => Err("wrong_channels"),
    }
}

pub fn evaluate(line: &mut [u8]) -> Result<Verdict, &'static str> {
    crate::parse::parse(line)
        .as_ref()
        .ok_or(INVALID)
        .and_then(check)
}
