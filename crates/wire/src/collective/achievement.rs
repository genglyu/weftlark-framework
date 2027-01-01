//! Offline practice history in protocol/examples/learning/achievement.md.
use crate::lock::fields;
use crate::parse::{grade, grade_name};
use serde_json::{Value, json};
use weftlark::achievement::{Milestone, review as compare};

fn evaluate(v: &Value) -> Option<Value> {
    if !fields(v, &["initial", "rounds"]) {
        return None;
    }
    let mut state = v["initial"]
        .as_array()?
        .iter()
        .map(|value| grade(value).map(Milestone::new))
        .collect::<Option<Vec<_>>>()?;
    if state.is_empty() {
        return None;
    }
    let mut rounds = Vec::new();
    for step in v["rounds"].as_array()? {
        if !fields(step, &["candidate", "check", "kept"]) {
            return None;
        }
        let candidate = step["candidate"]
            .as_array()?
            .iter()
            .map(grade)
            .collect::<Option<Vec<_>>>()?;
        let result = compare(
            &mut state,
            &candidate,
            grade(&step["check"])?,
            step["kept"].as_bool()?,
        )?;
        rounds.push(json!({
            "first": result.first, "restored": result.restored, "lost": result.lost,
            "unknown": result.unknown, "credit": result.credit
        }));
    }
    let current: Vec<_> = state.iter().map(|x| grade_name(x.current())).collect();
    Some(json!({"rounds": rounds, "current": current}))
}

/// Use [`crate::parse::parse`] first to reject duplicate keys.
pub fn review(packet: &Value) -> Value {
    evaluate(packet).unwrap_or_default()
}
