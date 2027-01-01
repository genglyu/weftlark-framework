//! Evaluate one frozen pickup proposal from receiver-extracted measurements.
//! No group name, oracle stability bit, simulated truth or outcome is read.
//! The host separately checks sample origins, order, units and model coverage,
//! then submits the result with the other Recovery 1 checks.
#![forbid(unsafe_code)]

use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark::Grade;
use weftlark::recovery::evidence::{Band, Error, forecast};
use weftlark_wire::lock::{hash, hex};
use weftlark_wire::parse::parse;

const V3: &[u8] = include_bytes!("../../../examples/recovery_lab/policy_v3.py");
const PIN: &str = "3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718";
const SCALE: u32 = 1_000_000;

fn position(value: &Value) -> Option<u32> {
    let x = value.as_u64()?;
    (x <= 200).then_some(x as u32)
}

fn reading(value: &Value) -> Option<Band> {
    let [l, h] = value.as_array()?.as_slice() else {
        return None;
    };
    let low = l.as_u64()?;
    let high = h.as_u64()?;
    (low <= high && high <= u64::from(SCALE)).then_some(Band {
        low: low as u32,
        high: high as u32,
    })
}

fn evaluate(v: Value) -> Option<Value> {
    if v.as_object()?.len() != 9 || v["method"] != PIN || v["station"] != 180 {
        return None;
    }
    let model = v["model"].as_bool()?;
    let current = reading(&v["mu"])?;
    let x = position(&v["x"])?;
    let center = i64::from(x).checked_add(v["offset"].as_i64()?)?;
    let limit = v["limit"].as_u64()?;
    let stiffness = v["stiffness"].as_u64()?;
    if !(0..=200).contains(&center)
        || !(1..=100).contains(&limit)
        || !(1..=1000).contains(&stiffness)
    {
        return None;
    }
    let prior = v.get("prior")?;
    let earlier = if prior.is_null() {
        None
    } else {
        if prior.as_object()?.len() != 2 {
            return None;
        }
        Some((reading(&prior["mu"])?, x.abs_diff(position(&prior["x"])?)))
    };

    // Match the original V3 route. Offset corrects the approach only.
    // Exposure is the object's displacement, never the empty tool's travel.
    let (ratio, speed) = if current.low < 300_000 {
        (1000, 5)
    } else if stiffness < 900 {
        (950, 10)
    } else {
        (850, 10)
    };
    let force_mn = limit * ratio;
    // Retain the receiver's 1 mN margin. Round the requirement upwards.
    let required = ((4501_u64 + speed * 25) * 1_000_000_000).div_ceil(force_mn * stiffness);
    let (grade, reason, bounds) = if !model {
        ("unknown", "model", None)
    } else {
        match forecast(current, earlier, x.abs_diff(180), 10_000, 30_000) {
            Err(Error::Malformed) => return None,
            Err(Error::Conflict) => ("unknown", "conflict", None),
            Ok(band) => {
                let g = u32::try_from(required).map_or(Grade::Fail, |r| band.grade(r));
                match g {
                    Grade::Pass => ("pass", "covered", Some(band)),
                    Grade::Fail => ("fail", "insufficient", Some(band)),
                    Grade::Unknown => ("unknown", "overlap", Some(band)),
                }
            }
        }
    };
    Some(json!({"grade":grade,"reason":reason,
        "lower_ppm":bounds.map(|b| b.low),"upper_ppm":bounds.map(|b| b.high),
        "required_ppm":required,
        "route":{"x":center,"station":180,"force_mn":force_mn,"speed":speed}}))
}

fn main() -> io::Result<()> {
    assert_eq!(hex(&hash(V3)), PIN, "review the changed procedure first");
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let reply = parse(&mut line?).and_then(evaluate).unwrap_or(Value::Null);
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
