//! Transition 1. A consultation never grants a write or confirms physical takeover.
//!
//! One constant-space monitor per live intent. Feed ordered, receiver-owned facts
//! after checking Lock 1, the delegation and the domain evidence. The base gate,
//! a local watchdog, fallback execution and independent verification remain required.

use crate::{Digest, Grade, Id, MAX_TIME, Phase};

mod guard;
pub use guard::{Branch, Guard, GuardError, Intent};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Window {
    pub opened_ns: u64,
    pub until_ns: u64,
    pub limit_ns: u64,
    pub deadline_ns: u64,
    pub tick_ns: u64,
    pub ttl_ns: u64,
    pub review_ns: u64,
    pub transfer_ns: u64,
    pub recovery_ns: u64,
}

/// Independent domain checks, backed by the original evidence.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Findings {
    pub recovery: Grade,
    pub maintain: Grade,
    pub entry: Grade,
    pub path: Grade,
    pub release: Grade,
    pub evidence: Digest,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Frame {
    pub sample: u32,
    pub sampled_ns: u64,
    pub error_ns: u64,
    pub clear: bool,
    pub findings: Findings,
}

/// Bind this arrival to the original intent before queueing it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Reply {
    pub intent: Digest,
    pub arrived_ns: u64,
    pub recommend: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Inspection {
    pub now_ns: u64,
    pub current: Option<Digest>,
    pub phase: Phase,
    /// Only newly arrived replies. Silence does not erase an earlier arrival.
    pub reply: Option<Reply>,
    pub frame: Option<Frame>,
}

/// The preceding successful write to this resource. A candidate or an ack
/// cannot supply this input. Key and binding are checked by the endpoint.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Dispatch {
    pub seq: u32,
    pub starts_ns: u64,
    pub ends_ns: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Await {
    Effect,
    Entry,
    Release,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Delay {
    Pending,
    Reobserve,
    Entry,
    Path,
    Release,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Hazard {
    MonitorGap,
    ReserveLost,
    Expired,
    Declined,
    Missing,
    Stale,
    Blocked,
    NoRecovery,
    TransferLate,
    CannotMaintain,
    LastReview,
    TransferTimeout,
    PathLost,
    InFlight,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[must_use = "an assessment alone does not change the controller or apply protection"]
pub enum Decision {
    /// Consider A for one more tick.
    Keep(Delay),
    /// Consider the first transition command. Actual handoff still needs evidence.
    Offer,
    /// Continue the loaded transition, still under supervision.
    Advance(Await),
    /// The receiving conditions have been witnessed. No write or task verdict.
    Admit,
    /// End the consultation and request independent platform handling.
    Protect(Hazard),
    /// Honor the existing barrier or invalidation.
    Inactive,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    InvalidTransition,
    InvalidWindow,
    ClosedTransition,
    ClockRegression,
    ObsoleteConsult,
    WrongConsult,
    DuplicateReply,
    InvalidArrival,
    InvalidTimeline,
    SampleOrder,
    InvalidDispatch,
}

/// A single consultation. A terminal answer or malformed trace cannot be retried.
#[derive(Debug)]
pub struct Consult {
    window: Window,
    id: Digest,
    previous: u64,
    arrival: Option<u64>,
    sample: Option<(u32, u64)>,
    // Fixed takeover deadline, last observed dispatch sequence.
    transfer: Option<(u64, u32)>,
    closed: bool,
}

impl Window {
    /// The trusted caller binds `id` to the entire frozen intent including modes.
    pub fn open(self, id: Digest, source: Id, target: Id) -> Result<Consult, Error> {
        if !source.valid()
            || !target.valid()
            || [
                self.opened_ns,
                self.until_ns,
                self.limit_ns,
                self.deadline_ns,
                self.tick_ns,
                self.ttl_ns,
                self.review_ns,
                self.transfer_ns,
                self.recovery_ns,
            ]
            .iter()
            .any(|&v| v > MAX_TIME)
        {
            return Err(Error::InvalidTransition);
        }
        if source == target
            || self.opened_ns >= self.until_ns
            || self.until_ns > self.limit_ns
            || self.limit_ns > self.deadline_ns
            || self.tick_ns == 0
            || self.tick_ns >= self.ttl_ns
            || self.review_ns < self.tick_ns
            || self.transfer_ns < self.tick_ns
        {
            return Err(Error::InvalidWindow);
        }
        Ok(Consult {
            window: self,
            id,
            previous: self.opened_ns,
            arrival: None,
            sample: None,
            transfer: None,
            closed: false,
        })
    }
}

impl Consult {
    /// Test a candidate without recording any observations, consuming a reply
    /// or advancing the watchdog. Supply the last transition write after offer.
    pub fn preview(&self, write: Option<Dispatch>, input: Inspection) -> Result<Decision, Error> {
        Self { ..*self }.assess(write, input)
    }

    /// Latest next check in this consultation. The caller must also honor shorter
    /// external deadlines, including observation expiry and pending commands.
    pub fn next_review(&self) -> Option<u64> {
        (!self.closed).then(|| {
            let w = self.window;
            (self.previous + w.review_ns)
                .min(self.transfer.map_or(w.until_ns, |(end, _)| end))
                .min(w.limit_ns.saturating_sub(w.recovery_ns))
                .max(self.previous)
        })
    }

    /// Consume the current decision exactly once. Tick the base watchdog first.
    pub fn inspect(&mut self, input: Inspection) -> Result<Decision, Error> {
        self.assess(None, input)
    }

    /// Follow a real transition write, preserving the original time and recovery
    /// budgets. The latest sample and dispatch must both advance.
    pub fn follow(&mut self, write: Dispatch, input: Inspection) -> Result<Decision, Error> {
        self.assess(Some(write), input)
    }

    fn assess(&mut self, write: Option<Dispatch>, input: Inspection) -> Result<Decision, Error> {
        if self.closed {
            return Err(Error::ClosedTransition);
        }
        self.closed = true;
        if write.is_some_and(|d| d.seq == 0 || d.starts_ns > MAX_TIME || d.ends_ns > MAX_TIME) {
            return Err(Error::InvalidTransition);
        }
        match (self.transfer, write) {
            (None, None) => (),
            (Some(_), None) => return Err(Error::ClosedTransition),
            (Some((by, seq)), Some(d))
                if d.seq > seq
                    && d.starts_ns == self.previous
                    && d.ends_ns == self.previous + self.window.tick_ns =>
            {
                self.transfer = Some((by, d.seq));
            }
            _ => return Err(Error::InvalidDispatch),
        }
        let decision = self.evaluate(input, write)?;
        self.previous = input.now_ns;
        if decision == Decision::Offer {
            self.transfer = Some((input.now_ns + self.window.transfer_ns, 0));
        }
        self.closed = !matches!(
            decision,
            Decision::Keep(_) | Decision::Offer | Decision::Advance(_)
        );
        Ok(decision)
    }

    fn evaluate(&mut self, i: Inspection, write: Option<Dispatch>) -> Result<Decision, Error> {
        use Decision::*;
        use Error::*;
        use Grade::Pass;
        use Hazard::*;
        let now = i.now_ns;
        let w = self.window;
        if now > MAX_TIME
            || i.reply.is_some_and(|r| r.arrived_ns > MAX_TIME)
            || i.frame
                .is_some_and(|f| f.sample == 0 || f.sampled_ns > MAX_TIME || f.error_ns > MAX_TIME)
        {
            return Err(InvalidTransition);
        }
        if now < self.previous {
            return Err(ClockRegression);
        }
        if i.current.is_some_and(|v| v != self.id) {
            return Err(ObsoleteConsult);
        }
        if i.current.is_none() || i.phase != Phase::Running || now >= w.deadline_ns {
            return Ok(Inactive);
        }
        if let Some(r) = i.reply {
            if r.intent != self.id {
                return Err(WrongConsult);
            }
            if self.arrival.is_some() {
                return Err(DuplicateReply);
            }
            if !(self.previous..=now).contains(&r.arrived_ns) {
                return Err(InvalidArrival);
            }
            self.arrival = Some(r.arrived_ns);
        }
        if let Some(f) = i.frame {
            if f.sampled_ns < w.opened_ns + f.error_ns || f.sampled_ns + f.error_ns > now {
                return Err(InvalidTimeline);
            }
            if self
                .sample
                .is_some_and(|(id, t)| f.sample <= id || f.sampled_ns <= t)
            {
                return Err(SampleOrder);
            }
            self.sample = Some((f.sample, f.sampled_ns));
        }
        if now - self.previous > w.review_ns {
            return Ok(Protect(MonitorGap));
        }
        // Each two-operand sum fits u64. A three-operand sum need not.
        if now + w.recovery_ns > w.limit_ns {
            return Ok(Protect(ReserveLost));
        }
        if self.transfer.is_some_and(|(by, _)| now > by) {
            return Ok(Protect(TransferTimeout));
        }
        if self.transfer.is_none() && now >= w.until_ns {
            return Ok(Protect(Expired));
        }
        if i.reply.is_some_and(|r| !r.recommend) {
            return Ok(Protect(Declined));
        }
        let Some(f) = i.frame else {
            return Ok(Protect(Missing));
        };
        let lower = f.sampled_ns - f.error_ns;
        if now + w.tick_ns >= lower + w.ttl_ns {
            return Ok(Protect(Stale));
        }
        if !f.clear {
            return Ok(Protect(Blocked));
        }
        let g = f.findings;
        if g.recovery != Pass {
            return Ok(Protect(NoRecovery));
        }
        if let (Some((by, _)), Some(d)) = (self.transfer, write) {
            if now < d.ends_ns {
                return Ok(Protect(InFlight));
            }
            if g.path != Pass {
                return Ok(Protect(PathLost));
            }
            let wait = if lower < d.ends_ns {
                Await::Effect
            } else if g.entry != Pass {
                Await::Entry
            } else if g.release != Pass {
                Await::Release
            } else {
                return Ok(Admit);
            };
            if g.maintain != Pass {
                return Ok(Protect(CannotMaintain));
            }
            if now + w.review_ns > by {
                return Ok(Protect(TransferTimeout));
            }
            return Ok(Advance(wait));
        }
        let available = w.limit_ns - now - w.recovery_ns;
        if w.transfer_ns > available || now + w.transfer_ns >= w.deadline_ns {
            return Ok(Protect(TransferLate));
        }
        let delay = match self.arrival {
            None => Delay::Pending,
            Some(arrival) if lower <= arrival => Delay::Reobserve,
            _ if g.entry != Pass => Delay::Entry,
            _ if g.path != Pass => Delay::Path,
            _ if g.release != Pass => Delay::Release,
            _ => return Ok(Offer),
        };
        if g.maintain != Pass {
            return Ok(Protect(CannotMaintain));
        }
        let next = now + w.review_ns;
        if next > w.until_ns || w.review_ns > available || next >= w.deadline_ns {
            return Ok(Protect(LastReview));
        }
        Ok(Keep(delay))
    }
}
