//! Use 1 and Use 2. An additional veto and an audit of one candidate, never a grant.
//! The host owns the source conversions, domain evidence and interlock at use.
//! All scratch space is supplied by the installation, outside the control loop.
use crate::{Digest, Grade, Id, MAX_TIME};

mod guard;
pub use guard::*;

/// Attestation from an independent, continuously observing platform monitor.
/// Both endpoints are included. Two matching snapshots cannot produce a span.
/// The seal covers the complete grant, roster and clock mapping revisions, plus
/// the monitor's persistent loss counter. The platform validates provenance.
#[derive(Debug, Clone, Copy)]
pub struct Coverage {
    pub seal: Digest,
    pub from_ns: u64,
    pub through_ns: u64,
    pub intact: Grade,
}

/// Continuity of a single binding from installation to the *current* use point.
/// Feed every loss to this instance, even if the dependency already recovered.
/// Its decision can only narrow authority. The caller still has to serialize
/// use with revocation and independently enforce the deadline and C3.
#[derive(Debug)]
pub struct Continuity {
    seal: Digest,
    start: u64,
    last: u64,
    loss: Option<Grade>,
}

impl Continuity {
    pub fn new(seal: Digest, at_ns: u64) -> Option<Self> {
        (at_ns <= MAX_TIME).then_some(Self {
            seal,
            start: at_ns,
            last: at_ns,
            loss: None,
        })
    }

    /// Unknown or broken evidence closes this binding permanently. A receipt
    /// ending in the future cannot attest even the part up to the present.
    pub fn check(&mut self, now: u64, span: Option<Coverage>) -> Grade {
        if let Some(loss) = self.loss {
            return loss;
        }
        let grade = match span {
            Some(s) if s.seal != self.seal || s.intact == Grade::Fail => Grade::Fail,
            Some(s)
                if (self.last..=MAX_TIME).contains(&now)
                    && (self.start..=self.last).contains(&s.from_ns)
                    && s.through_ns == now =>
            {
                s.intact
            }
            _ => Grade::Unknown,
        };
        if grade == Grade::Pass {
            self.last = now;
        } else {
            self.loss = Some(grade);
        }
        grade
    }
}

/// Trusted projection of the sealed intent. `intent` covers all fields including
/// the operating instance, exact command, roster and ordered requirements.
#[derive(Clone, Copy, Debug)]
pub struct Window {
    pub intent: Digest,
    pub accepted_ns: u64,
    pub expires_ns: u64,
    pub deadline_ns: u64,
    pub plan_until_ns: u64,
    pub tick_ns: u64,
    pub watch_ns: u64,
}

#[derive(Clone, Copy, Debug)]
pub struct Check {
    pub at_ns: u64,
    pub current: Option<Digest>,
    pub authority: Grade,
    pub bound_ns: Option<u64>,
}

#[derive(Clone, Copy, Debug)]
pub struct Fact {
    pub sample: u32,
    pub evidence: Digest,
    pub mapping: Option<Digest>,
    pub lower_ns: u64,
    pub upper_ns: u64,
    pub arrived_ns: u64,
    pub until_ns: u64,
    pub state: Grade,
}

impl Fact {
    fn follows(self, old: Self) -> bool {
        if self.sample == old.sample {
            self.evidence == old.evidence
                && self.lower_ns == old.lower_ns
                && self.upper_ns == old.upper_ns
                && self.arrived_ns == old.arrived_ns
                && self.until_ns <= old.until_ns
        } else {
            self.sample > old.sample
                && self.evidence != old.evidence
                && self.lower_ns > old.lower_ns
                && self.arrived_ns >= old.arrived_ns
        }
    }
}

/// Supply exactly one slot per requirement, in the protocol's ASCII name order.
/// A clock conversion without a reliable error bound is `Fact::mapping = None`.
#[derive(Debug)]
pub struct Requirement {
    name: Id,
    continuous: bool,
    mapping: Digest,
    ttl_ns: u64,
    previous: Option<Fact>,
}

impl Requirement {
    pub fn new(name: Id, continuous: bool, mapping: Digest, ttl_ns: u64) -> Self {
        Self {
            name,
            continuous,
            mapping,
            ttl_ns,
            previous: None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Decision {
    /// Only the time part of the permission, independent of conditions.
    pub open: bool,
    pub verdict: Grade,
    pub reason: &'static str,
    pub condition: Option<Id>,
    pub next_ns: Option<u64>,
}

#[derive(Debug, Clone, Copy)]
pub struct Actual {
    pub intent: Digest,
    pub written: bool,
    pub at_ns: Option<u64>,
    pub intact: Grade,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Report {
    pub state: &'static str,
    pub reason: &'static str,
}

#[derive(Debug, Clone, Copy)]
enum Phase {
    New,
    Checked { from: u64, through: u64, next: u64 },
    Running { last: u64, next: u64 },
    Closed,
}

/// Validate installed names and bounds once outside the control loop.
/// Each new candidate exclusively borrows the slots for its own history.
pub struct Requirements<'a>(&'a mut [Requirement]);

impl<'a> Requirements<'a> {
    pub fn prepare(rules: &'a mut [Requirement]) -> Option<Self> {
        if !rules.iter().any(|r| r.continuous) {
            return None;
        }
        for (i, r) in rules.iter().enumerate() {
            if !r.name.valid()
                || !(1..=MAX_TIME).contains(&r.ttl_ns)
                || rules[..i].iter().any(|p| p.name == r.name)
            {
                return None;
            }
        }
        Some(Self(rules))
    }

    /// Begin a distinct candidate after C3 has checked its sequence.
    pub fn start(&mut self, window: Window) -> Option<Attempt<'_>> {
        Attempt::begin(window, self.0)
    }
}

/// One object per C3 candidate. There is deliberately no way to resume,
/// change the command, substitute another member, or release a claim here.
pub struct Attempt<'a> {
    window: Window,
    rules: &'a mut [Requirement],
    phase: Phase,
}

impl<'a> Attempt<'a> {
    /// Convenience for a single record. Prefer [`Requirements::prepare`] for repeated use.
    pub fn new(window: Window, rules: &'a mut [Requirement]) -> Option<Self> {
        Self::begin(window, Requirements::prepare(rules)?.0)
    }
    fn begin(window: Window, rules: &'a mut [Requirement]) -> Option<Self> {
        let w = window;
        if !(w.accepted_ns < w.expires_ns
            && w.expires_ns <= w.deadline_ns
            && w.deadline_ns <= MAX_TIME
            && w.plan_until_ns <= MAX_TIME
            && (1..=MAX_TIME).contains(&w.tick_ns)
            && (1..=MAX_TIME).contains(&w.watch_ns))
        {
            return None;
        }
        for r in &mut *rules {
            r.previous = None;
        }
        Some(Self {
            window,
            rules,
            phase: Phase::New,
        })
    }

    /// Invoke only at the last cancellable point. This consumes the one
    /// opportunity to start, even on a refusal. A pass cannot be queued.
    pub fn first(&mut self, check: Check, facts: impl FnMut(Id) -> Option<Fact>) -> Decision {
        self.review(check, facts, true, |_, _| None)
    }

    /// Report writer evidence separately. Missing evidence can never be
    /// translated into a known refusal. Keep the original proof externally.
    pub fn record(&mut self, actual: Option<Actual>) -> Report {
        let phase = core::mem::replace(&mut self.phase, Phase::Closed);
        let Some(a) = actual else {
            return Report {
                state: "unknown",
                reason: "unobserved",
            };
        };
        if a.intent != self.window.intent {
            return Report {
                state: "unknown",
                reason: "unrelated",
            };
        }
        if !a.written {
            return Report {
                state: "withheld",
                reason: "withheld",
            };
        }
        let reason = if let Phase::Checked {
            from,
            through,
            next,
        } = phase
        {
            match a.at_ns {
                None => "untimed",
                Some(t) if !(from..=through).contains(&t) => "outside_bound",
                Some(_) if a.intact == Grade::Fail => "interrupted",
                Some(_) if a.intact == Grade::Unknown => "unverified",
                Some(last) => {
                    self.phase = Phase::Running { last, next };
                    "confirmed"
                }
            }
        } else {
            "denied"
        };
        Report {
            state: "written",
            reason,
        }
    }

    /// Drive this independently of messages. The previous exclusive bound
    /// also applies to the time needed to respond to this check.
    pub fn watch(&mut self, check: Check, facts: impl FnMut(Id) -> Option<Fact>) -> Decision {
        self.review(check, facts, false, |_, _| None)
    }

    fn review(
        &mut self,
        c: Check,
        mut facts: impl FnMut(Id) -> Option<Fact>,
        first: bool,
        guards: impl FnOnce(u64, u64) -> Option<(&'static str, Id)>,
    ) -> Decision {
        let phase = core::mem::replace(&mut self.phase, Phase::Closed);
        let w = self.window;
        let now = c.at_ns;
        let open = (w.accepted_ns..w.expires_ns).contains(&now);
        let stop = |reason, condition| Decision {
            open,
            reason,
            condition,
            next_ns: None,
            verdict: match reason {
                "unbound" | "authority_unknown" | "unbounded" | "missing" | "untrusted_time"
                | "unavailable" | "unproved" | "guard_missing" | "guard_indirect" | "guard_gap"
                | "guard_unknown" | "guard_uncovered" => Grade::Unknown,
                _ => Grade::Fail,
            },
        };
        let previous = match (phase, first) {
            (Phase::New, true) => None,
            (Phase::Running { last, .. }, false) if now < last => {
                return stop("clock_regression", None);
            }
            (Phase::Running { next, .. }, false) => Some(next),
            _ => return stop("inactive", None),
        };
        if !open {
            return stop("closed", None);
        }
        match c.current {
            None => return stop("unbound", None),
            Some(id) if id != w.intent => return stop("replaced", None),
            _ => {}
        }
        match c.authority {
            Grade::Fail => return stop("revoked", None),
            Grade::Unknown => return stop("authority_unknown", None),
            Grade::Pass => {}
        }
        let Some(cost) = c.bound_ns.filter(|&n| n <= MAX_TIME) else {
            return stop("unbounded", None);
        };
        let latest = now + cost;
        // Every deadline fits MAX_TIME. Saturation is always outside it.
        let end = if first {
            latest.saturating_add(w.tick_ns)
        } else {
            latest
        };
        if previous.is_some_and(|t| latest >= t) {
            return stop("gap", None);
        }
        let mut next = w.expires_ns.min(w.plan_until_ns);
        if end >= next {
            return stop("expired", None);
        }
        if cost >= w.watch_ns {
            return stop("gap", None);
        }
        if let Some((reason, name)) = guards(now, cost) {
            return stop(reason, Some(name));
        }
        next = next.min(now + w.watch_ns);
        for r in &mut *self.rules {
            if !first && !r.continuous {
                continue;
            }
            let why = |reason| stop(reason, Some(r.name));
            let Some(f) = facts(r.name) else {
                return why("missing");
            };
            if f.mapping != Some(r.mapping) {
                return why("untrusted_time");
            }
            if f.sample == 0
                || f.until_ns > MAX_TIME
                || !(w.accepted_ns <= f.lower_ns
                    && f.lower_ns <= f.upper_ns
                    && f.upper_ns <= f.arrived_ns
                    && f.arrived_ns <= now)
            {
                return why("unavailable");
            }
            if r.previous.is_some_and(|p| !f.follows(p)) {
                return why("replay");
            }
            match f.state {
                Grade::Fail => return why("blocked"),
                Grade::Unknown => return why("unproved"),
                Grade::Pass => {}
            }
            let until = f.until_ns.min(f.lower_ns + r.ttl_ns);
            if (if r.continuous { end } else { latest }) >= until {
                return why("stale");
            }
            if r.continuous {
                next = next.min(until);
            }
            r.previous = Some(f);
        }
        self.phase = if first {
            Phase::Checked {
                from: now,
                through: latest,
                next,
            }
        } else {
            Phase::Running { last: now, next }
        };
        Decision {
            open,
            verdict: Grade::Pass,
            reason: "ok",
            condition: None,
            next_ns: Some(next),
        }
    }
}
