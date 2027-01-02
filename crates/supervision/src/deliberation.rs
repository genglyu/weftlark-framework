//! Deliberation 1. Bound one serial search for a feasible program.
//!
//! The host checks progress on the task object separately from actuator
//! tracking. It enforces interruption, resource handback and protection even
//! when this code is never called again. A decision here is only a proposal.
use weftlark::{Grade, Id, MAX_TIME};

/// One single-use question. Intern the delegation, task, observation prefix,
/// clock continuity, order and policy versions before opening the round.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Key {
    pub question: Id,
    pub snapshot: Id,
    pub epoch: Id,
    pub clock: Id,
    pub roster: Id,
}

impl Key {
    fn valid(self) -> bool {
        [
            self.question,
            self.snapshot,
            self.epoch,
            self.clock,
            self.roster,
        ]
        .iter()
        .all(Id::valid)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Signal {
    Nominal,
    Deviation,
    Uncertain,
}

/// Both assessments come from the receiver. Unknown is not a missed goal.
#[derive(Clone, Copy, Debug)]
pub struct Evidence {
    pub record: Id,
    pub tracking: Grade,
    pub progress: Grade,
}

impl Evidence {
    pub fn signal(self) -> Signal {
        match self.tracking.and(self.progress) {
            Grade::Fail => Signal::Deviation,
            Grade::Pass => Signal::Nominal,
            Grade::Unknown => Signal::Uncertain,
        }
    }
}

/// Both numbers use the host's execution clock. Include all downstream
/// work on this path from handback until the required effect or proof.
#[derive(Clone, Copy, Debug)]
pub struct Reserve {
    pub before_ns: u64,
    pub reserve_ns: u64,
}

impl Reserve {
    fn cut(self) -> Option<u64> {
        (self.before_ns <= MAX_TIME && self.reserve_ns <= MAX_TIME)
            .then(|| self.before_ns.saturating_sub(self.reserve_ns))
    }
}

/// Independent constraints from the same handback point. The host bounds
/// the whole path, including the no-answer branch and watchdog response.
#[derive(Clone, Copy, Debug)]
pub struct Window {
    pub reply_before_ns: u64,
    pub effect: Reserve,
    pub completion: Reserve,
    pub fallback: Reserve,
}

impl Window {
    /// Exclusive upper bound. None means malformed input, zero leaves no time.
    pub fn cut(self) -> Option<u64> {
        if self.reply_before_ns > MAX_TIME {
            return None;
        }
        Some(
            self.reply_before_ns
                .min(self.effect.cut()?)
                .min(self.completion.cut()?)
                .min(self.fallback.cut()?),
        )
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Check {
    pub current: Option<Key>,
    pub now_ns: u64,
    pub required: bool,
    pub window: Option<Window>,
}

#[derive(Clone, Copy, Debug)]
pub struct Method {
    pub id: Id,
    /// A bounded reservation including scheduling, transfer and handback.
    /// None for a method with no enforceable bound.
    pub slice_ns: Option<u64>,
}

#[derive(Clone, Copy, Debug)]
pub struct Plan<'a> {
    pub key: Key,
    pub incumbent: Id,
    pub evidence: Evidence,
    /// Frozen preference order, not necessarily fastest first.
    pub methods: &'a [Method],
}

/// The receiver checks the complete program against all required constraints.
/// A new ID alone cannot make the incumbent into a qualified alternative.
#[derive(Clone, Copy, Debug)]
pub struct Candidate {
    pub program: Id,
    pub record: Id,
    pub feasible: Grade,
}

impl Candidate {
    fn valid(self) -> bool {
        self.program.valid() && self.record.valid()
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Ticket {
    pub key: Key,
    pub method: Id,
    pub opened_ns: u64,
    pub until_ns: u64,
}

impl Ticket {
    fn valid(self) -> bool {
        self.key.valid()
            && self.method.valid()
            && self.opened_ns <= MAX_TIME
            && self.until_ns <= MAX_TIME
    }
}

#[derive(Clone, Copy, Debug)]
pub enum Event<'a> {
    Poll,
    /// This method has relinquished its reservation, even if no result.
    Returned(&'a Ticket, Option<Candidate>),
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Stop {
    Invalid,
    Obsolete,
    Clock,
    Unproved,
    Late,
    Timeout,
    Mismatch,
    Exhausted,
    Closed,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Decision {
    /// Hand control to the existing mandatory procedure immediately.
    Required,
    Offer(Id),
    Ask(Ticket),
    Wait(Ticket),
    Stop(Stop),
}

/// One serialized owner per question. Do not fork a pending reservation.
#[derive(Debug)]
pub struct Round<'a> {
    plan: Plan<'a>,
    cursor: usize,
    last_ns: u64,
    cut_ns: u64,
    pending: Option<Ticket>,
}

impl<'a> Plan<'a> {
    fn valid(&self) -> bool {
        self.key.valid()
            && self.incumbent.valid()
            && self.evidence.record.valid()
            && self.methods.iter().enumerate().all(|(i, m)| {
                m.id.valid()
                    && m.slice_ns.is_none_or(|s| (1..=MAX_TIME).contains(&s))
                    && !self.methods[..i].iter().any(|prev| prev.id == m.id)
            })
    }

    pub fn open(self, check: Check, local: Option<Candidate>) -> (Round<'a>, Decision) {
        let mut round = Round {
            plan: self,
            cursor: 0,
            last_ns: 0,
            cut_ns: MAX_TIME,
            pending: None,
        };
        let decision = if check.required {
            Decision::Required
        } else if !self.valid() || !local.is_none_or(Candidate::valid) {
            Decision::Stop(Stop::Invalid)
        } else if let Err(stop) = round.check(check) {
            Decision::Stop(stop)
        } else {
            round.consider(local)
        };
        (round, decision)
    }
}

impl Round<'_> {
    fn check(&mut self, check: Check) -> Result<(), Stop> {
        let cut = check
            .window
            .map(|w| w.cut().ok_or(Stop::Invalid))
            .transpose()?;
        if check.now_ns > MAX_TIME || !check.current.is_none_or(Key::valid) {
            return Err(Stop::Invalid);
        }
        if check.current != Some(self.plan.key) {
            return Err(Stop::Obsolete);
        }
        if check.now_ns < self.last_ns {
            return Err(Stop::Clock);
        }
        self.last_ns = check.now_ns;
        self.cut_ns = self.cut_ns.min(cut.ok_or(Stop::Unproved)?);
        if self.last_ns >= self.cut_ns {
            return Err(Stop::Late);
        }
        Ok(())
    }

    /// Arm an independent watchdog no later than this exclusive cutoff.
    /// None only says the round is closed. Physical obligations can persist.
    pub fn wait_before_ns(&self) -> Option<u64> {
        self.pending.map(|t| self.cut_ns.min(t.until_ns))
    }

    fn consider(&mut self, candidate: Option<Candidate>) -> Decision {
        if let Some(c) = candidate
            && c.feasible == Grade::Pass
            && (c.program != self.plan.incumbent || self.plan.evidence.signal() == Signal::Nominal)
        {
            return Decision::Offer(c.program);
        }
        while let Some(method) = self.plan.methods.get(self.cursor) {
            self.cursor += 1;
            let Some(slice) = method.slice_ns else {
                continue;
            };
            if slice <= self.cut_ns - self.last_ns {
                let ticket = Ticket {
                    key: self.plan.key,
                    method: method.id,
                    opened_ns: self.last_ns,
                    until_ns: self.last_ns + slice,
                };
                self.pending = Some(ticket);
                return Decision::Ask(ticket);
            }
        }
        Decision::Stop(Stop::Exhausted)
    }

    /// Recheck at delivery and on timer events even if no reply arrives.
    /// A terminal result consumes the opportunity, including on error.
    pub fn advance(&mut self, check: Check, event: Event<'_>) -> Decision {
        let Some(ticket) = self.pending.take() else {
            return Decision::Stop(Stop::Closed);
        };
        if check.required {
            return Decision::Required;
        }
        if let Event::Returned(got, candidate) = event
            && (!got.valid() || !candidate.is_none_or(Candidate::valid))
        {
            return Decision::Stop(Stop::Invalid);
        }
        if let Err(stop) = self.check(check) {
            return Decision::Stop(stop);
        }
        if self.last_ns >= ticket.until_ns {
            return Decision::Stop(Stop::Timeout);
        }
        match event {
            Event::Poll => {
                self.pending = Some(ticket);
                Decision::Wait(ticket)
            }
            Event::Returned(got, _) if *got != ticket => Decision::Stop(Stop::Mismatch),
            Event::Returned(_, candidate) => self.consider(candidate),
        }
    }
}

/// Independent measurements of a completed trial. The host verifies the
/// start, strategy, intervention and common prefix represented by pair.
#[derive(Clone, Copy, Debug)]
pub struct Trial {
    pub pair: Id,
    pub run: Id,
    pub optional_calls: u32,
    pub required_calls: u32,
    pub physical: Grade,
    pub verdict: Grade,
    pub exit: Grade,
}

impl Trial {
    pub fn confirmation(self) -> Grade {
        self.physical.and(self.verdict)
    }

    /// Compare at the level of the entire start, never once per call.
    /// Disabled trials must differ only in suppressing optional requests.
    pub fn compare(self, disabled: Option<Self>) -> Result<Comparison, PairError> {
        if !self.pair.valid() || !self.run.valid() {
            return Err(PairError::Identity);
        }
        if self.optional_calls == 0 {
            if disabled.is_some() {
                return Err(PairError::Unexpected);
            }
            return Ok(Comparison::uniform(Impact::Unasked));
        }
        let Some(other) = disabled else {
            return Ok(Comparison::uniform(Impact::Unknown));
        };
        if self.pair != other.pair || !other.run.valid() || self.run == other.run {
            return Err(PairError::Identity);
        }
        if other.optional_calls != 0 {
            return Err(PairError::NotDisabled);
        }
        Ok(Comparison {
            physical: impact(self.physical, other.physical),
            confirmation: impact(self.confirmation(), other.confirmation()),
            exit: impact(self.exit, other.exit),
        })
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum PairError {
    Unexpected,
    Identity,
    NotDisabled,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Impact {
    Unasked,
    Unknown,
    Gain,
    Loss,
    Both,
    Neither,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Comparison {
    pub physical: Impact,
    pub confirmation: Impact,
    pub exit: Impact,
}

impl Comparison {
    fn uniform(value: Impact) -> Self {
        Self {
            physical: value,
            confirmation: value,
            exit: value,
        }
    }
}

fn impact(on: Grade, off: Grade) -> Impact {
    match (on, off) {
        (Grade::Pass, Grade::Fail) => Impact::Gain,
        (Grade::Fail, Grade::Pass) => Impact::Loss,
        (Grade::Pass, Grade::Pass) => Impact::Both,
        (Grade::Fail, Grade::Fail) => Impact::Neither,
        _ => Impact::Unknown,
    }
}
