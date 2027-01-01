//! A receiver for one synthetic fixture. It never executes Python or writes
//! hardware. A separate simulator supplies the original assessment, five fresh
//! observations, local test permission and the enrolled fixture guarantee.
//! Each line is a separate branch. The host owns the originals and consumption.
#![forbid(unsafe_code)]

use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark_wire::lock::{hash, hex, manifest_id};
use weftlark_wire::parse::{parse, time};
use weftlark_wire::recovery::{answer, review};

const PROCEDURE: &[u8] = include_bytes!("../../../examples/recovery_lab/policy_v3.py");
const PIN: &str = "3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718";
const TICK: u64 = 1_000_000; // Logical time only.

fn grade(ok: bool) -> &'static str {
    if ok { "pass" } else { "unknown" }
}

fn id(v: &Value) -> String {
    hex(&manifest_id(v))
}

fn propose(input: Value) -> Option<Value> {
    let c = &input["contract"];
    let a = &input["assessment"];
    let r = &input["reading"];
    if input.as_object()?.len() != 3
        || r.as_object()?.len() != 18
        || a["op"] != "assess"
        || c["limit"] != 2
        || r["method"] != PIN
    {
        return None;
    }
    let when = time(&r["at_ns"])?;
    let first = time(&r["first_ns"])?;
    // Five consecutive read-only operations. The sample precedes reception
    // within the last simulated tick. There is no physical latency claim.
    if when.checked_sub(first)? != 4 * TICK + 100 {
        return None;
    }
    let stable = r["stable"].as_bool()?;
    let permit = r["permit"].as_bool()?;
    let identity = r["identity"].as_bool()?;
    let empty = r["empty"].as_bool()?;
    let movement = r["move"].as_bool()?;
    let contact = r["contact"].as_bool()?;
    let loss_allowed = r["drop"].as_bool()?;
    let confidence = r["confidence_pct"].as_u64()?;
    let position = r["x"].as_i64()?;
    let offset = r["offset"].as_i64()?;
    let x = position.checked_add(offset)?;
    let station = r["station"].as_i64()?;
    let limit = r["limit"].as_u64()?;
    let mu = r["mu_low"].as_u64()?; // hundredths
    let stiffness = r["stiffness"].as_u64()?; // thousandths
    let budget = r["budget"].as_u64()?;
    if confidence > 100 || limit > 100 || mu > 100 || stiffness > 1000 {
        return None;
    }

    // Interpret only the frozen proposal's parameters. The simulator must
    // compare each later action with this route before applying it.
    let (per_mille, speed) = if mu < 30 {
        (1000, 5)
    } else if stiffness < 900 {
        (950, 10)
    } else {
        (850, 10)
    };
    let force_mn = limit * per_mille;
    let route = json!({"x":x, "force_mn":force_mn, "speed":speed, "station":station});
    let entry = empty
        && confidence >= 80
        && (0..=200).contains(&position)
        && (0..=200).contains(&x)
        && station == 180;
    // Additional receiver rule. Require the lower bound to exceed the
    // simulator's peak carrying load, including a 1 mN rounding margin.
    // Static contact for the entire path is a separate fixture guarantee.
    let capacity = force_mn * mu * stiffness;
    let coverage = stable && capacity >= (4501 + 25 * speed) * 100_000;
    let authority = permit && movement && contact && loss_allowed && budget >= 19;

    let mut samples = r.as_object()?.clone();
    for k in ["method", "stable", "permit", "budget"] {
        samples.remove(k);
    }
    let plan = json!({
        "task":a["task"], "run":a["run"], "attempt":1, "after":a["proof"],
        "origin":"procedure", "method":PIN, "hypotheses":null,
        "route":id(&json!([route,hex(&hash(include_bytes!("recover_pick.rs")))])),
        "snapshot":id(&json!([a["task"],samples])), "sample_ns":r["first_ns"],
        "until_ns":first.checked_add(5*TICK)?.to_string(),
        "need_ns":(20*TICK).to_string()
    });
    let select = json!({
        "op":"select", "at_ns":r["at_ns"], "current":id(&plan), "plan":plan,
        "identity":grade(identity), "entry":grade(entry),
        "coverage":grade(coverage), "authority":grade(authority)
    });
    let packet = json!({"contract":c,"events":[a,select]});
    let result = answer(review(&packet)?);
    Some(json!({"packet":packet, "answer":result, "route":route}))
}

fn main() -> io::Result<()> {
    assert_eq!(
        hex(&hash(PROCEDURE)),
        PIN,
        "review the changed procedure first"
    );
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let result = parse(&mut line?).and_then(propose).unwrap_or(Value::Null);
        writeln!(out, "{result}")?;
        out.flush()?;
    }
    Ok(())
}
