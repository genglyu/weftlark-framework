//! JSON Lines adapter for the pure comparison in protocol/examples/decisions/discrimination.md.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark::Grade;
use weftlark::residual::Band;
use weftlark::sampling::discrimination::{Alternative, Contrast, Error, compare, preview};
use weftlark_wire::parse::parse;

fn bands(v: &Value) -> Option<Vec<Band>> {
    v.as_array()?
        .iter()
        .map(|item| {
            let [a, b] = item.as_array()?.as_slice() else {
                return None;
            };
            Some(Band {
                low: i32::try_from(a.as_i64()?).ok()?,
                high: i32::try_from(b.as_i64()?).ok()?,
            })
        })
        .collect()
}

fn evaluate(v: Value) -> Option<Value> {
    if v.as_object()?.len() != 2 {
        return None;
    }
    let reading = bands(&v["reading"])?;
    let data = v["rows"]
        .as_array()?
        .iter()
        .map(|row| {
            let [value, predicted] = row.as_array()?.as_slice() else {
                return None;
            };
            let g = match value.as_str()? {
                "pass" => Grade::Pass,
                "fail" => Grade::Fail,
                "unknown" => Grade::Unknown,
                _ => return None,
            };
            Some((g, bands(predicted)?))
        })
        .collect::<Option<Vec<_>>>()?;
    let rows = data
        .iter()
        .map(|(g, b)| Alternative {
            condition: *g,
            predicted: b,
        })
        .collect::<Vec<_>>();
    let preview = match preview(&rows).ok()? {
        Contrast::Common(Grade::Pass) => "common_pass",
        Contrast::Common(Grade::Fail) => "common_fail",
        Contrast::Common(Grade::Unknown) | Contrast::Unresolved => "unresolved",
        Contrast::Overlap => "overlap",
        Contrast::Separated => "separated",
    };
    let (remaining, condition) = match compare(&rows, &reading) {
        Ok(r) => (
            r.remaining,
            match r.condition {
                Grade::Pass => "pass",
                Grade::Fail => "fail",
                Grade::Unknown => "unknown",
            },
        ),
        Err(Error::Conflict) => (0, "conflict"),
        Err(_) => return None,
    };
    Some(json!({"preview":preview,"remaining":remaining,"condition":condition}))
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
