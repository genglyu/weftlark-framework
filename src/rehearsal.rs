//! Optional, single-quantity method selection for one Forecast 1 branch.
//!
//! A bound is supplied by the receiver for the exact domain, method and
//! installed inputs. An approximation cannot certify its own error. A
//! conditional prediction is never a command, a measurement or a task result.

use crate::{Digest, Grade, MAX_TIME, residual::Band};

/// The host pins the job, ordered method table, acceptance interval, units,
/// horizon, assumptions and snapshot together. Invalidate it on any change.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Question {
    pub job: Digest,
    pub domain: Digest,
    pub accept: Band,
    pub issued_ns: u64,
    pub until_ns: u64,
    /// Leave time for downstream handling, even if the answer arrives early.
    pub reserve_ns: u64,
}

/// Receiver-verified worst-case margins for this domain. A percentile or
/// maximum on a few held-out trials is insufficient.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Coverage {
    pub domain: Digest,
    pub radius: u32,
    /// Bound from dispatch until the result can be checked, including queues.
    pub cost_ns: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Method {
    pub id: Digest,
    pub coverage: Option<Coverage>,
}

/// A request to compute a prediction in an isolated environment.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Ticket {
    pub job: Digest,
    pub method: Digest,
    pub started_ns: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Prediction {
    /// Candidate's predicted interval before the receiver's error margin.
    pub band: Band,
    pub trace: Digest,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Skip {
    Unverified,
    DifferentDomain,
    InsufficientTime,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reason {
    Inside,
    Outside,
    Unresolved,
    Conflict,
    Budget,
    Overrun,
    Clock,
    Obsolete,
    Mismatch,
    Invalid,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    /// Start this method once, then poll for silence or submit its result.
    Try(Ticket),
    Waiting,
    Done {
        grade: Grade,
        reason: Reason,
    },
    /// A previous answer is never reissued.
    Closed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Event {
    Poll,
    /// None means that this method could not produce a result.
    Reply(Ticket, Option<Prediction>),
}

/// Mutable, single-consumer session. Retain the original inputs and each
/// attempted method, its reply, receipt time and trace in the host's audit.
pub struct Review<'a> {
    question: Question,
    methods: &'a [Method],
    cursor: usize,
    now: u64,
    pending: Option<(Ticket, Coverage)>,
    common: Option<(i64, i64)>,
    closed: bool,
}

impl<'a> Review<'a> {
    /// Check a fixed preference order. A method can appear at most once.
    /// Unknown error or cost is represented by an absent coverage record.
    pub fn new(question: Question, methods: &'a [Method]) -> Result<Self, Reason> {
        if question.issued_ns >= question.until_ns
            || question.until_ns > MAX_TIME
            || question.reserve_ns > MAX_TIME
            || question.accept.low > question.accept.high
            || methods.is_empty()
            || methods.iter().enumerate().any(|(i, m)| {
                m.coverage
                    .is_some_and(|c| c.cost_ns == 0 || c.cost_ns > MAX_TIME)
                    || methods[..i].iter().any(|prev| prev.id == m.id)
            })
        {
            return Err(Reason::Invalid);
        }
        Ok(Self {
            question,
            methods,
            cursor: 0,
            now: question.issued_ns,
            pending: None,
            common: None,
            closed: false,
        })
    }

    /// Start with a poll. Re-read the execution clock and live job identity
    /// locally on every poll or reply. Revocation is final for this review.
    /// Once a ticket has been issued, concurrent polling cannot reissue it.
    pub fn advance(&mut self, now_ns: u64, current: Option<Digest>, event: Event) -> Step {
        self.advance_with(now_ns, current, event, |_, _| {})
    }

    /// Additionally report methods passed over during selection. The host
    /// can retain these reasons even if a subsequent method succeeds.
    pub fn advance_with(
        &mut self,
        now_ns: u64,
        current: Option<Digest>,
        event: Event,
        mut skip: impl FnMut(Digest, Skip),
    ) -> Step {
        if self.closed {
            return Step::Closed;
        }
        if current != Some(self.question.job) {
            return self.done(Reason::Obsolete);
        }
        if !(self.now..=MAX_TIME).contains(&now_ns) {
            return self.done(Reason::Clock);
        }
        self.now = now_ns;
        if self.now + self.question.reserve_ns >= self.question.until_ns {
            return self.done(Reason::Budget);
        }
        if let Some((ticket, coverage)) = self.pending {
            if now_ns > ticket.started_ns + coverage.cost_ns {
                return self.done(Reason::Overrun);
            }
            let Event::Reply(received, prediction) = event else {
                return Step::Waiting;
            };
            if ticket != received {
                return self.done(Reason::Mismatch);
            }
            self.pending = None;
            if let Some(p) = prediction
                && let Some(reason) = self.assess(p.band, coverage.radius)
            {
                return self.done(reason);
            }
        } else if !matches!(event, Event::Poll) {
            return self.done(Reason::Mismatch);
        }

        let available = self.question.until_ns - now_ns - self.question.reserve_ns;
        let mut reason = Reason::Unresolved;
        while let Some(m) = self.methods.get(self.cursor) {
            self.cursor += 1;
            // An audit callback that unwinds must not leave a usable
            // continuation with part of the method history missing.
            self.closed = true;
            let Some(c) = m.coverage else {
                skip(m.id, Skip::Unverified);
                continue;
            };
            if c.domain != self.question.domain {
                skip(m.id, Skip::DifferentDomain);
                continue;
            }
            if c.cost_ns >= available {
                skip(m.id, Skip::InsufficientTime);
                reason = Reason::Budget;
                continue;
            }
            self.closed = false;
            let ticket = Ticket {
                job: self.question.job,
                method: m.id,
                started_ns: now_ns,
            };
            self.pending = Some((ticket, c));
            return Step::Try(ticket);
        }
        self.done(reason)
    }

    fn assess(&mut self, band: Band, radius: u32) -> Option<Reason> {
        if band.low > band.high {
            return Some(Reason::Invalid);
        }
        let lo = i64::from(band.low) - i64::from(radius);
        let hi = i64::from(band.high) + i64::from(radius);
        // All credible bounds on the same quantity must be consistent.
        // Their intersection never becomes a new, tighter prediction.
        let (a, b) = self.common.unwrap_or((lo, hi));
        let common = (a.max(lo), b.min(hi));
        if common.0 > common.1 {
            return Some(Reason::Conflict);
        }
        self.common = Some(common);
        let lower = i64::from(self.question.accept.low);
        let upper = i64::from(self.question.accept.high);
        if lo >= lower && hi <= upper {
            Some(Reason::Inside)
        } else if hi < lower || lo > upper {
            Some(Reason::Outside)
        } else {
            None
        }
    }

    fn done(&mut self, reason: Reason) -> Step {
        self.closed = true;
        let grade = match reason {
            Reason::Inside => Grade::Pass,
            Reason::Outside => Grade::Fail,
            _ => Grade::Unknown,
        };
        Step::Done { grade, reason }
    }
}
