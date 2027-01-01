//! Paired offline scoring for protocol/examples/learning/coverage.md. The core selector
//! never sees a result row, even when replaying a complete batch.
use crate::lock::fields;
use crate::parse::{grade, grade_name};
use serde_json::{Value, json};
use weftlark::{Grade, coverage::Menu};

fn matrix(value: &Value) -> Option<Vec<Vec<Grade>>> {
    value
        .as_array()?
        .iter()
        .map(|row| row.as_array()?.iter().map(grade).collect())
        .collect()
}

fn report(menu: Menu<'_, Vec<Grade>>, rows: &[Vec<Grade>]) -> Value {
    let choice = menu.choice();
    let score = choice.filter(|_| !rows.is_empty()).map(|picked| {
        let mut witnessed = vec![false; rows.len()];
        let mut best = 0usize;
        for j in menu.eligible() {
            let mut count = 0;
            for (row, seen) in rows.iter().zip(&mut witnessed) {
                if row[j] == Grade::Pass {
                    *seen = true;
                    count += 1;
                }
            }
            best = best.max(count);
        }
        let covered: Vec<_> = witnessed
            .iter()
            .enumerate()
            .filter_map(|(i, &hit)| hit.then_some(i))
            .collect();
        let selected: Vec<_> = rows.iter().map(|row| grade_name(row[picked])).collect();
        json!({"covered": covered, "best": best, "selected": selected})
    });
    json!({"choice": choice, "score": score})
}

fn evaluate(v: &Value) -> Option<Value> {
    if !fields(v, &["checks", "current", "retain", "rows"]) {
        return None;
    }
    let current = match &v["current"] {
        Value::Null => None,
        index => Some(usize::try_from(index.as_u64()?).ok()?),
    };
    let retain: Vec<_> = v["retain"]
        .as_array()?
        .iter()
        .map(Value::as_bool)
        .collect::<Option<_>>()?;
    let checks = matrix(&v["checks"])?;
    let full = Menu::new(&checks, current, None).ok()?;
    let retained = Menu::new(&checks, current, Some(&retain)).ok()?;
    let rows = matrix(&v["rows"])?;
    if rows.iter().any(|row| row.len() != retain.len()) {
        return None;
    }
    Some(json!({"full": report(full, &rows), "retained": report(retained, &rows)}))
}

/// Parse with [`crate::parse::parse`] first to reject duplicate keys.
pub fn review(packet: &Value) -> Value {
    evaluate(packet).unwrap_or_default()
}
