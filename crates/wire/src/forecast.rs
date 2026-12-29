//! Forecast 1. The receiver supplies the active question and arrival time.
//! Accepted hints still need an ordinary request, review and commit.
use crate::lock::{digest, fields, hex, manifest_id};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use weftlark::{Id, MAX_TIME};

pub const VERSION: &str = "1";
const INVALID: &str = "invalid_forecast";

fn token(v: &Value) -> bool {
    v.as_str().is_some_and(Id::is_token)
}
fn time(v: &Value) -> Option<u64> {
    let s = v.as_str()?;
    if (s.len() > 1 && s.starts_with('0')) || !s.bytes().all(|c| c.is_ascii_digit()) {
        return None;
    }
    s.parse().ok().filter(|&t| t <= MAX_TIME)
}
fn job(v: &Value) -> bool {
    let names = ["branch", "candidate", "condition"];
    fields(v, &names) && names.iter().all(|&k| token(&v[k]))
}
fn prediction(v: &Value) -> bool {
    fields(v, &["branch", "trace", "grade"])
        && token(&v["branch"])
        && digest(&v["trace"])
        && matches!(v["grade"].as_str(), Some("pass" | "fail" | "unknown"))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Decision<'a> {
    pub stage: &'static str,
    pub hint: Option<&'a str>,
}

/// Use trusted local data for `query`, `current` and `now_ns`. This offline
/// checker cannot check the underlying traces or prove model accuracy.
pub fn check(input: &Value) -> Result<Decision<'_>, &'static str> {
    let q = &input["query"];
    let r = &input["reply"];
    let now = time(&input["now_ns"]).ok_or(INVALID)?;
    let start = time(&q["issued_ns"]).ok_or(INVALID)?;
    let deadline = time(&q["until_ns"]).ok_or(INVALID)?;
    let request = q["request"]
        .as_u64()
        .filter(|&v| v <= u32::MAX as u64)
        .ok_or(INVALID)?;
    let jobs = q["jobs"].as_array().ok_or(INVALID)?;
    let predictions = r["predictions"].as_array().ok_or(INVALID)?;
    if !fields(input, &["query", "reply", "current", "now_ns"])
        || !(input["current"].is_null() || digest(&input["current"]))
        || !fields(
            q,
            &[
                "forecast",
                "pin",
                "run",
                "task",
                "generation",
                "request",
                "goal",
                "snapshot",
                "method",
                "issued_ns",
                "until_ns",
                "jobs",
            ],
        )
        || q["forecast"] != VERSION
        || !["run", "task", "goal"].iter().all(|&k| token(&q[k]))
        || !["pin", "snapshot", "method"].iter().all(|&k| digest(&q[k]))
        || !q["generation"]
            .as_u64()
            .is_some_and(|g| g > 0 && g <= u32::MAX as u64)
        || !jobs.iter().all(job)
        || !fields(r, &["forecast", "query", "choice", "predictions"])
        || r["forecast"] != VERSION
        || !digest(&r["query"])
        || !(r["choice"].is_null() || token(&r["choice"]))
        || !predictions.iter().all(prediction)
    {
        return Err(INVALID);
    }
    let mut branches = BTreeMap::new();
    let mut pairs = BTreeSet::new();
    if jobs.is_empty() {
        return Err("invalid_jobs");
    }
    for j in jobs {
        let branch = j["branch"].as_str().ok_or(INVALID)?;
        let candidate = j["candidate"].as_str().ok_or(INVALID)?;
        let condition = j["condition"].as_str().ok_or(INVALID)?;
        if q["run"] == branch
            || branches.insert(branch, candidate).is_some()
            || !pairs.insert((candidate, condition))
        {
            return Err("invalid_jobs");
        }
    }
    let id = hex(&manifest_id(q));
    if r["query"] != id {
        return Err("wrong_query");
    }
    if input["current"] != id {
        return Err("obsolete_forecast");
    }
    if deadline <= start || now < start {
        return Err("invalid_window");
    }
    if now >= deadline {
        return Err("expired_forecast");
    }
    let choice = r["choice"].as_str();
    let mut passed = true;
    for p in predictions {
        let b = p["branch"].as_str().ok_or(INVALID)?;
        let candidate = branches.remove(b).ok_or("invalid_predictions")?;
        if choice == Some(candidate) && p["grade"] != "pass" {
            passed = false;
        }
    }
    if let Some(candidate) = choice {
        if !pairs.iter().any(|(name, _)| *name == candidate) {
            return Err("unknown_candidate");
        }
        if !branches.is_empty() {
            return Err("incomplete_forecast");
        }
        if !passed {
            return Err("inadmissible");
        }
    }
    Ok(Decision {
        stage: if request == 0 { "plan" } else { "review" },
        hint: choice,
    })
}

/// One execution-time question, held by the receiver. Replace or drop this
/// value to invalidate its reply. Keep at most one active value per request
/// and use fresh branch identities whenever issuing a question. A received
/// answer consumes the value, even on error. The application is responsible
/// for authenticating the model and validating its referenced evidence.
///
/// The offline computation and JSON parsing belong off the control path.
/// An accepted answer produces only advice. The caller must deliver it via
/// the original forecast route, with a fresh clock, and await local review.
#[derive(Debug)]
pub struct PendingReview {
    input: Value,
    help: weftlark::Help,
    pin: weftlark::Digest,
}

impl PendingReview {
    pub fn issue<P, A, S>(
        query: Value,
        endpoint: &weftlark::Endpoint<P, A, S>,
        names: &crate::Names,
    ) -> Result<Self, &'static str>
    where
        S: weftlark::Storage,
        P: weftlark::Platform<S>,
        A: weftlark::Audit<S>,
    {
        let help = endpoint.resource().help().ok_or("obsolete_forecast")?;
        let pin = endpoint.binding_id();
        let id = hex(&manifest_id(&query));
        let mut input = serde_json::json!({
            "current":id, "now_ns":query["issued_ns"],
            "reply":{"forecast":VERSION,"query":id,"choice":null,"predictions":[]}
        });
        input["query"] = query;
        check(&input)?;
        let q = &input["query"];
        if endpoint.draining()
            || q["pin"] != hex(&pin)
            || q["run"].as_str() != names.resolve(&endpoint.scope().run())
            || q["task"].as_str() != names.resolve(&help.key.task)
            || q["generation"] != help.key.generation
            || q["goal"].as_str() != names.resolve(&help.goal)
            || q["request"] != help.request.request
        {
            return Err("obsolete_forecast");
        }
        if time(&q["until_ns"]).ok_or(INVALID)? > help.request.until_ns {
            return Err("invalid_window");
        }
        Ok(Self { input, help, pin })
    }

    pub fn receive<P, A, S>(
        mut self,
        reply: Value,
        endpoint: &weftlark::Endpoint<P, A, S>,
        names: &mut crate::Names,
        read_clock: impl FnOnce() -> u64,
    ) -> Result<Option<weftlark::Advice>, &'static str>
    where
        S: weftlark::Storage,
        P: weftlark::Platform<S>,
        A: weftlark::Audit<S>,
    {
        if endpoint.draining()
            || endpoint.binding_id() != self.pin
            || endpoint.resource().help() != Some(self.help)
        {
            return Err("obsolete_forecast");
        }
        self.input["reply"] = reply;
        let decision = check(&self.input)?;
        let q = &self.input["query"];
        let now = read_clock();
        if now > MAX_TIME || now < time(&q["issued_ns"]).ok_or(INVALID)? {
            return Err("invalid_window");
        }
        if now >= time(&q["until_ns"]).ok_or(INVALID)? {
            return Err("expired_forecast");
        }
        decision
            .hint
            .map(|s| {
                Ok(weftlark::Advice {
                    request: self.help.request.request,
                    context: self.help.context,
                    goal: self.help.goal,
                    hint: names.intern(s).map_err(|_| INVALID)?,
                })
            })
            .transpose()
    }
}
