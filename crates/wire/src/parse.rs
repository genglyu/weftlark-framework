//! Common protocol field checks. The shared decoder also serves the UI adapter.
use serde_json::Value;
use weftlark::{Grade, Id, MAX_TIME};
pub use weftlark_json::parse;

pub(crate) fn token(v: &Value) -> bool {
    v.as_str().is_some_and(Id::is_token)
}
/// Read a canonical nanosecond string in the protocol time range.
pub fn time(v: &Value) -> Option<u64> {
    let s = v.as_str()?;
    if (s.len() > 1 && s.starts_with('0')) || !s.bytes().all(|c| c.is_ascii_digit()) {
        return None;
    }
    s.parse().ok().filter(|&t| t <= MAX_TIME)
}

pub(crate) fn grade(v: &Value) -> Option<Grade> {
    match v.as_str()? {
        "pass" => Some(Grade::Pass),
        "fail" => Some(Grade::Fail),
        "unknown" => Some(Grade::Unknown),
        _ => None,
    }
}

pub(crate) fn grade_name(g: Grade) -> &'static str {
    match g {
        Grade::Pass => "pass",
        Grade::Fail => "fail",
        Grade::Unknown => "unknown",
    }
}

pub(crate) fn positive(v: &Value) -> bool {
    v.as_u64().is_some_and(|n| n > 0 && n <= u32::MAX as u64)
}
