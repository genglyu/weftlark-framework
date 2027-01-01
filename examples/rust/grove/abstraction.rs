//! Independent JSON Lines adapter for protocol/profiles/planning/abstraction-v1.md.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark::Grade;
use weftlark_grove::abstraction::{Basis, Kind, Review, Row, review};
use weftlark_wire::parse::parse;

fn basis(v: &Value) -> Option<Basis<'_>> {
    if v.as_object()?.len() != 6 {
        return None;
    }
    Some(Basis {
        task: v.get("task")?.as_str()?,
        phase: v.get("phase")?.as_str()?,
        domain: v.get("domain")?.as_str()?,
        model: v.get("model")?.as_str()?,
        epoch: v.get("epoch")?.as_str()?,
        plans: v
            .get("plans")?
            .as_array()?
            .iter()
            .map(Value::as_str)
            .collect::<Option<_>>()?,
    })
}

fn grade(v: &Value) -> Option<Grade> {
    match v.as_str()? {
        "pass" => Some(Grade::Pass),
        "fail" => Some(Grade::Fail),
        "unknown" => Some(Grade::Unknown),
        _ => None,
    }
}

fn evaluate(v: Value) -> Option<Value> {
    if v.as_object()?.len() != 5 || v.get("abstraction")? != "1" {
        return None;
    }
    let expected = basis(v.get("basis")?)?;
    let current = match v.get("current")? {
        Value::Null => None,
        now => Some(basis(now)?),
    };
    let rows = v
        .get("rows")?
        .as_array()?
        .iter()
        .map(|row| {
            let [seen, key, grades] = row.as_array()?.as_slice() else {
                return None;
            };
            Some(Row {
                seen: seen.as_str()?,
                key: key.as_str()?,
                grades: grades
                    .as_array()?
                    .iter()
                    .map(grade)
                    .collect::<Option<_>>()?,
            })
        })
        .collect::<Option<Vec<_>>>()?;
    let mut groups = Vec::new();
    let state = match review(&expected, current.as_ref(), grade(v.get("scope")?)?, &rows).ok()? {
        Review::Reviewed(items) => {
            for g in items {
                let kind = match g.kind {
                    Kind::Common => "common",
                    Kind::NoPlan => "no_plan",
                    Kind::Blind => "blind",
                    Kind::Loss => "loss",
                    Kind::Unknown => "unknown",
                };
                groups.push(json!({"key":g.key,"count":g.count,"kind":kind,
                                   "common":g.common,"against":g.against}));
            }
            "reviewed"
        }
        Review::Stale => "stale",
        Review::Outside => "outside",
        Review::Unproved => "unproved",
    };
    Some(json!({"state":state, "groups":groups}))
}

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let result = parse(&mut line?).and_then(evaluate).unwrap_or(Value::Null);
        writeln!(out, "{result}")?;
        out.flush()?;
    }
    Ok(())
}
