//! Recovery 1. A selection consumes a task attempt, never a device grant.
//!
//! Keep one serialized task per mission. The host authenticates the contract,
//! opens evidence and checks the current plan independently. Persist the event
//! log and evidence identities atomically, including unsuccessful selections.
//! Replay the complete trusted prefix after restart. A timeout, an invalid
//! record or a silent peer must never disable independent physical protection.

pub mod evidence;

use crate::{Digest, Grade, MAX_TIME};
use Grade::{Fail, Pass, Unknown};

/// The first run is the contract digest. Later runs are the selected plan ID.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Binding {
    pub task: Digest,
    pub run: Digest,
    pub attempt: u32,
}

/// Host assessment including independent mission and exit evidence.
#[derive(Debug, Clone, Copy)]
pub struct Assessment {
    pub binding: Binding,
    pub sample_ns: u64,
    pub proof: Digest,
    pub actual: Grade,
    pub effect: Grade,
    pub goal: Grade,
    pub history: Grade,
    pub exit: Grade,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Origin {
    Planned,
    Procedure,
}

/// A plan for the *next* attempt, anchored in the attempt that just ended.
#[derive(Debug)]
pub struct Plan {
    pub binding: Binding,
    pub after: Digest,
    pub origin: Origin,
    pub method: Digest,
    pub route: Digest,
    pub hypotheses: Option<Digest>,
    pub snapshot: Digest,
    pub sample_ns: u64,
    pub until_ns: u64,
    pub need_ns: u64,
}

/// Local facts only. `current` is absent on revocation or missing evidence.
/// The caller computes `id` over all fields of the actual plan using Lock 1.
#[derive(Debug)]
pub struct Selection {
    pub plan: Plan,
    pub id: Digest,
    pub current: Option<Digest>,
    pub identity: Grade,
    pub entry: Grade,
    pub coverage: Grade,
    pub authority: Grade,
}

#[derive(Debug)]
pub enum Event<'a> {
    Assess(&'a Assessment),
    Select(&'a Selection),
    Violation {
        task: Digest,
        attempt: u32,
        proof: Digest,
    },
}

/// Prepare is a one-shot request to seek a new delegation. All other
/// decisions, including Plan and Done, confer no new attempt or release.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Decision {
    Initial,
    Violation,
    Verified,
    Deadline,
    History,
    Goal,
    Execution,
    Effect,
    Outstanding,
    Budget,
    Unmet,
    Stale,
    Snapshot,
    Authority,
    Identity,
    Entry,
    Alternatives,
    Reserve,
    Selected,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[must_use]
pub struct Report {
    pub decision: Decision,
    pub binding: Binding,
    /// Cumulative result of the original mission.
    pub goal: Grade,
    /// Current attempt only. Done may still have outstanding obligations.
    pub exit: Grade,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Invalid;

/// Allocation-free, non-clonable receiver. Never fork this ledger to retry.
#[derive(Debug)]
pub struct Task {
    binding: Binding,
    started: u64,
    last: u64,
    deadline: u64,
    limit: u32,
    goal: Grade,
    assessment: Option<Assessment>,
}

impl Task {
    /// `task` must be the digest of the authenticated complete contract.
    pub fn new(task: Digest, start_ns: u64, deadline_ns: u64, limit: u32) -> Result<Self, Invalid> {
        if start_ns >= deadline_ns || deadline_ns > MAX_TIME || limit == 0 {
            return Err(Invalid);
        }
        Ok(Self {
            binding: Binding {
                task,
                run: task,
                attempt: 1,
            },
            started: start_ns,
            last: start_ns,
            deadline: deadline_ns,
            limit,
            goal: Unknown,
            assessment: None,
        })
    }

    pub fn binding(&self) -> Binding {
        self.binding
    }

    fn report(&self, decision: Decision) -> Report {
        Report {
            decision,
            binding: self.binding,
            goal: self.goal,
            exit: self.assessment.map_or(Unknown, |a| a.exit),
        }
    }

    /// Recheck the budget without reissuing a prior selection.
    pub fn status(&self, now_ns: u64) -> Result<Report, Invalid> {
        if now_ns < self.last || now_ns > MAX_TIME {
            return Err(Invalid);
        }
        Ok(self.report(self.evaluate(now_ns)))
    }

    fn evaluate(&self, now: u64) -> Decision {
        match self.goal {
            Fail => return Decision::Violation,
            Pass => return Decision::Verified,
            Unknown => {}
        }
        if now >= self.deadline {
            return Decision::Deadline;
        }
        let Some(a) = self.assessment else {
            return Decision::Initial;
        };
        if a.history != Pass {
            Decision::History
        } else if a.goal != Fail {
            Decision::Goal
        } else if a.actual != Pass {
            Decision::Execution
        } else if a.effect != Fail {
            Decision::Effect
        } else if a.exit != Pass {
            Decision::Outstanding
        } else if self.binding.attempt >= self.limit {
            Decision::Budget
        } else {
            Decision::Unmet
        }
    }

    /// `claim` inserts one proof or snapshot into a task-wide original ledger.
    /// Return false on duplicates, aliases or capacity failure. Invalid input
    /// never advances this task. The host must stop on invalid history.
    pub fn apply(
        &mut self,
        at_ns: u64,
        event: Event<'_>,
        claim: impl FnOnce(Digest) -> bool,
    ) -> Result<Report, Invalid> {
        if at_ns <= self.last || at_ns > MAX_TIME {
            return Err(Invalid);
        }
        let decision = match event {
            Event::Violation {
                task,
                attempt,
                proof,
            } => {
                if task != self.binding.task
                    || !(1..=self.binding.attempt).contains(&attempt)
                    || !claim(proof)
                {
                    return Err(Invalid);
                }
                self.goal = Fail;
                Decision::Violation
            }
            Event::Assess(a) => {
                let since = self.assessment.map_or(self.started, |prev| prev.sample_ns);
                let violated = self.goal == Fail || a.history == Fail;
                if a.binding != self.binding
                    || a.sample_ns <= since
                    || a.sample_ns > at_ns
                    || (!violated && self.goal == Pass && (a.goal != Pass || a.history != Pass))
                    || self.assessment.is_some_and(|old| {
                        (old.actual != Unknown && a.actual != old.actual)
                            || (old.effect != Unknown && a.effect != old.effect)
                            || (old.exit == Pass && a.exit != Pass)
                    })
                    || !claim(a.proof)
                {
                    return Err(Invalid);
                }
                self.assessment = Some(*a);
                if violated {
                    self.goal = Fail;
                } else if a.goal == Pass && a.history == Pass && a.sample_ns < self.deadline {
                    self.goal = Pass;
                }
                self.evaluate(at_ns)
            }
            Event::Select(s) => {
                let p = &s.plan;
                let a = self.assessment.ok_or(Invalid)?;
                if p.binding != self.binding
                    || p.sample_ns >= p.until_ns
                    || p.sample_ns > at_ns
                    || p.until_ns > MAX_TIME
                    || !(1..=MAX_TIME).contains(&p.need_ns)
                    || !claim(p.snapshot)
                {
                    return Err(Invalid);
                }
                let decision = self.selection(at_ns, s, a.proof);
                if decision == Decision::Selected {
                    self.binding.attempt += 1; // evaluate checked the limit
                    self.binding.run = s.id;
                    self.started = at_ns;
                    self.assessment = None;
                }
                decision
            }
        };
        self.last = at_ns;
        Ok(self.report(decision))
    }

    fn selection(&self, now: u64, s: &Selection, after: Digest) -> Decision {
        let p = &s.plan;
        match self.evaluate(now) {
            Decision::Unmet => {}
            other => return other,
        }
        if p.after != after || s.current != Some(s.id) {
            Decision::Stale
        } else if p.sample_ns <= self.last || now >= p.until_ns {
            Decision::Snapshot
        } else if s.authority != Pass {
            Decision::Authority
        } else if s.identity != Pass {
            Decision::Identity
        } else if s.entry != Pass {
            Decision::Entry
        } else if s.coverage != Pass {
            Decision::Alternatives
        } else if p.need_ns >= self.deadline - now {
            Decision::Reserve
        } else {
            Decision::Selected
        }
    }
}
