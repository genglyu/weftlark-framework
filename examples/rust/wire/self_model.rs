//! One JSON line per calculation in protocol/examples/decisions/self-model.md.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark::Grade;
use weftlark::self_model::{Decision, Reading, assess};
use weftlark_wire::parse::parse;

fn evaluate(mut v: Value) -> Option<Value> {
    if v.as_object()?.len() != 4 {
        return None;
    }
    let complete = v.get("complete")?.as_bool()?;
    let observed = match v.get("observed")? {
        Value::Null => None,
        item => {
            let [i, n] = item.as_array()?.as_slice() else {
                return None;
            };
            Some(Reading {
                view: usize::try_from(u32::try_from(i.as_u64()?).ok()?).ok()?,
                report: u32::try_from(n.as_u64()?).ok()?,
            })
        }
    };
    let views: Vec<Vec<Vec<u32>>> = serde_json::from_value(v.get_mut("views")?.take()).ok()?;
    let rows = v
        .get("rows")?
        .as_array()?
        .iter()
        .map(|row| {
            row.as_array()?
                .iter()
                .map(|g| match g.as_str()? {
                    "pass" => Some(Grade::Pass),
                    "fail" => Some(Grade::Fail),
                    "unknown" => Some(Grade::Unknown),
                    _ => None,
                })
                .collect::<Option<Vec<_>>>()
        })
        .collect::<Option<Vec<_>>>()?;
    let review = assess(complete, &rows, &views, observed).ok()?;
    let (decision, action) = match review.decision {
        Decision::Common(i) => ("common", Some(i)),
        Decision::Excluded => ("excluded", None),
        Decision::Unknown => ("unknown", None),
        Decision::Conflict => ("conflict", None),
    };
    Some(json!({
        "decision": decision,
        "action": action,
        "view": review.suggestion.map(|s| s.view),
        "worst": review.suggestion.map(|s| s.worst),
        "remaining": review.remaining,
    }))
}

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let reply = parse(&mut line?).and_then(evaluate).unwrap_or(Value::Null);
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
