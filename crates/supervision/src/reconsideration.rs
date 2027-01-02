//! Reconsideration 1. Bound how long one local observation may lower the
//! priority of a method. A peer can suggest, but only a local check can renew.
//!
//! Keep one serialized owner per receiver, question, method and context.
//! The host maps aliases, verifies original evidence, presents every opportunity
//! and protects mandatory checks and the last feasible combination. No reply
//! completes a task, releases resources, authorizes an action or forces a retry.
use weftlark::{Id, MAX_TIME};

/// Use stable IDs in one local namespace. The epoch covers the plan, clock
/// continuity and dependency monitoring. Do not reuse it after a gap.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Scope {
    pub receiver: Id,
    pub question: Id,
    pub method: Id,
    pub context: Id,
    pub epoch: Id,
}

#[derive(Clone, Copy, Debug)]
pub struct Plan {
    pub scope: Scope,
    pub max_deferrals: u64,
    pub ttl_ns: u64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Guard {
    /// An alternative is available even after all earlier deferrals.
    Optional,
    /// Mandatory, last route, scheduled review or uncertain alternatives.
    Protected,
    /// Cannot pay for this method in this opportunity.
    Unfunded,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Effect {
    /// Complete attempt with no progress by the predeclared local test.
    Flat,
    Useful,
    Unknown,
}

#[derive(Clone, Copy, Debug)]
pub enum Event {
    /// The adapter could not decode the payload. Binding and clock loss
    /// still take precedence over the invalid record.
    Malformed,
    Peer,
    Offer {
        seq: u64,
        guard: Guard,
    },
    /// Bind the original read to the latest open offer. Use the lower bound on
    /// sample time, never a relay or arrival timestamp.
    Local {
        seq: u64,
        sampled_ns: u64,
        effect: Effect,
    },
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Reply {
    Hint,
    Budget,
    Defer,
    Recheck,
    Recorded,
    Cleared,
    Invalid,
    Obsolete,
}

/// One receiver's state. Discarding state loses all permission to defer.
#[derive(Debug)]
pub struct Review {
    plan: Plan,
    last_ns: u64,
    seq: u64,
    offered_ns: Option<u64>,
    sampled_ns: Option<u64>,
    remaining: u64,
    retired: bool,
}

impl Review {
    /// Start with no local evidence. A zero limit disables all deferrals.
    pub fn new(plan: Plan) -> Result<Self, Reply> {
        let s = plan.scope;
        if ![s.receiver, s.question, s.method, s.context, s.epoch]
            .iter()
            .all(Id::valid)
            || plan.max_deferrals > MAX_TIME
            || !(1..=MAX_TIME).contains(&plan.ttl_ns)
        {
            return Err(Reply::Invalid);
        }
        Ok(Self {
            plan,
            last_ns: 0,
            seq: 0,
            offered_ns: None,
            sampled_ns: None,
            remaining: 0,
            retired: false,
        })
    }

    fn clear(&mut self) {
        self.sampled_ns = None;
        self.remaining = 0;
    }

    fn retire(&mut self, reason: Reply) -> Reply {
        self.retired = true;
        self.offered_ns = None;
        self.clear();
        reason
    }

    /// Supply the independently observed binding on every call. Pass `None`
    /// on loss of monitoring. Both invalid and obsolete close the instance.
    #[must_use]
    pub fn apply(&mut self, current: Option<Scope>, now_ns: u64, event: Event) -> Reply {
        if self.retired || current != Some(self.plan.scope) || now_ns < self.last_ns {
            return self.retire(Reply::Obsolete);
        }
        if now_ns > MAX_TIME {
            return self.retire(Reply::Invalid);
        }
        self.last_ns = now_ns;
        if self
            .sampled_ns
            .is_some_and(|start| now_ns - start >= self.plan.ttl_ns)
        {
            self.clear();
        }
        match event {
            Event::Malformed => self.retire(Reply::Invalid),
            Event::Peer => Reply::Hint,
            Event::Offer { seq, guard } => {
                if seq > MAX_TIME || seq != self.seq + 1 {
                    return self.retire(Reply::Invalid);
                }
                self.seq = seq;
                self.offered_ns = (guard != Guard::Unfunded).then_some(now_ns);
                match guard {
                    Guard::Unfunded => Reply::Budget,
                    Guard::Optional if self.remaining > 0 => {
                        self.remaining -= 1;
                        Reply::Defer
                    }
                    _ => {
                        self.clear();
                        Reply::Recheck
                    }
                }
            }
            Event::Local {
                seq,
                sampled_ns,
                effect,
            } => {
                if seq != self.seq
                    || sampled_ns > now_ns
                    || self
                        .offered_ns
                        .take()
                        .is_none_or(|start| sampled_ns < start)
                {
                    return self.retire(Reply::Invalid);
                }
                if effect == Effect::Flat && now_ns - sampled_ns < self.plan.ttl_ns {
                    self.remaining = self.plan.max_deferrals;
                    self.sampled_ns = Some(sampled_ns);
                    Reply::Recorded
                } else {
                    self.clear();
                    Reply::Cleared
                }
            }
        }
    }
}
