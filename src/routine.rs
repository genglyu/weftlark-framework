//! Bounded local composition of single-tick primitives (Routine 1).
//!
//! Bind a fresh machine to one authenticated run and one ordinary writer. The
//! application checks the installed program, physical source roots, original
//! observations and run binding before delivering events. A [`Decision::Call`]
//! is only a candidate for [`crate::Resource`]. Neither a dispatch nor a
//! device acknowledgement advances the graph. The next branch needs separate
//! measurements of execution and outcome. Keep polling during silence.
//!
//! No I/O, allocator or hashing is required with [`Inline`] storage. The
//! caller supplies room for distinct original observations for this run.
//! Any exhausted budget stops the routine without releasing the resource.

use crate::{
    Buffer, Check, Digest, Error, Id, Inline, Key, MAX_TIME, Observe, Proposal, Stamp, Storage,
    Write, types::names,
};

names! { State {
    Ready => "ready",
    Proposed => "proposed",
    Written => "written",
    Ask => "ask",
    Finish => "finish",
} }

names! { Reason {
    Clock => "clock",
    Stopped => "stopped",
    Deadline => "deadline",
    Timeout => "timeout",
    Window => "window",
    Order => "order",
    Sample => "sample",
    Blocked => "blocked",
    Rule => "rule",
    Limit => "limit",
    Mismatch => "mismatch",
    Conflict => "conflict",
    Unexecuted => "unexecuted",
    Unknown => "unknown",
    Capacity => "capacity",
    Primitive => "primitive",
} }

names! { Finding {
    Pass => "pass",
    Fail => "fail",
    Unknown => "unknown",
    Conflict => "conflict",
} }

/// Index references are resolved at installation. Both test edges must move
/// forward. Only a completed call may take a back edge.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Node {
    If {
        input: usize,
        at_least: i32,
        yes: usize,
        no: usize,
    },
    Call {
        action: usize,
        pass: usize,
        fail: usize,
    },
    Ask,
    Finish,
}

/// One original sensor source and its inclusive acceptance range.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Test {
    pub source: Id,
    pub unit: Id,
    pub min: i32,
    pub max: i32,
}

/// A trusted, installed candidate generator. Keep implementations pure and
/// bounded. Use an application enum to mix implementations in a single table.
/// Custom primitives need their own installation identity and replay rules.
pub trait Primitive<S: Storage> {
    fn valid(&self, inputs: usize, axes: usize) -> bool;
    fn propose(&self, previous: &S::Array<i32>, frame: &Observe<S>) -> Check<S::Array<i32>>;
}

/// Move each command toward its target by at most the specified step.
/// A zero step holds the previous command on that axis.
#[derive(Clone, Debug)]
pub struct Approach<S: Storage = Inline> {
    pub target: S::Array<i32>,
    pub step: S::Array<i32>,
}

impl<S: Storage> Primitive<S> for Approach<S> {
    fn valid(&self, _: usize, axes: usize) -> bool {
        self.target.len() == axes
            && self.step.len() == axes
            && self.step.as_slice().iter().all(|&step| step >= 0)
    }

    fn propose(&self, previous: &S::Array<i32>, _: &Observe<S>) -> Check<S::Array<i32>> {
        if !self.valid(0, previous.len()) {
            return Err(Error::InvalidProfile);
        }
        S::Array::collect(
            previous
                .as_slice()
                .iter()
                .zip(self.target.as_slice())
                .zip(self.step.as_slice())
                .map(|((&p, &target), &step)| {
                    target.clamp(p.saturating_sub(step), p.saturating_add(step))
                }),
        )
    }
}

/// The controller and its two distinct evidence contracts.
pub struct Action<'a, P> {
    pub primitive: P,
    pub criterion: Id,
    pub execution: &'a [Test],
    pub outcome: &'a [Test],
}

pub struct Program<'a, P> {
    pub inputs: usize,
    pub actions: &'a [Action<'a, P>],
    pub nodes: &'a [Node],
    pub limit: u32,
    pub tick_ns: u64,
    pub ttl_ns: u64,
    pub wait_ns: u64,
}

/// One adapter-bound instance. Use a new ID for each fresh delegation.
/// The last dispatched command is a reference for slew limits only.
pub struct Run<S: Storage = Inline> {
    pub id: Id,
    pub writer: Id,
    pub key: Key,
    pub clock: Id,
    pub context: Id,
    pub starts_ns: u64,
    pub deadline_ns: u64,
    pub initial: S::Array<i32>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Reading {
    pub source: Id,
    pub unit: Id,
    pub stamp: Stamp,
    pub value: i32,
    /// Identity of the original acquisition, preserved across retransmission.
    pub proof: Digest,
}

/// The adapter must resolve the exact write and authenticate the originals.
/// Supply execution slots first, then outcome slots, including missing slots.
pub struct Evidence<'a> {
    pub run: Id,
    pub key: Key,
    pub seq: u32,
    pub criterion: Id,
    pub readings: &'a [Option<Reading>],
}

pub enum Event<'a, S: Storage = Inline> {
    Tick,
    Stop,
    Sense(&'a Observe<S>),
    /// None for an unresolved, misbound or uncertain dispatch.
    Written(Option<(Id, &'a Write<S>)>),
    /// None for a report that could not be bound to the original write.
    Effect(Option<Evidence<'a>>),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Decision<S: Storage = Inline> {
    Idle,
    Ignored,
    Call {
        action: usize,
        proposal: Proposal<S>,
    },
    Wait,
    Next(usize),
    Ask(Reason),
    Finish,
}

/// Both findings remain available even when the routine cannot continue.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Findings {
    pub execution: Finding,
    pub outcome: Finding,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Step<S: Storage = Inline> {
    pub decision: Decision<S>,
    pub findings: Option<Findings>,
}

/// All state is run-local. Neither the program nor its action library can be
/// replaced while an invocation is pending.
pub struct Machine<'a, S: Storage = Inline, P = Approach<S>> {
    program: Program<'a, P>,
    run: Run<S>,
    originals: &'a mut [Digest],
    used: usize,
    state: State,
    pc: usize,
    calls: u32,
    sample: u32,
    now: u64,
    since: u64,
    pending: Option<Proposal<S>>,
}

impl<'a, S: Storage, P: Primitive<S>> Machine<'a, S, P> {
    /// Check the entire graph and both sensor tables before the first call.
    /// With a fixed budget, provision at most `limit * max_readings_per_call`
    /// slots. A smaller ledger stops the run when full. Never rotate out a
    /// proof during a run.
    pub fn start(program: Program<'a, P>, run: Run<S>, originals: &'a mut [Digest]) -> Check<Self> {
        let n = program.nodes.len();
        if n == 0
            || program.actions.is_empty()
            || program.limit == 0
            || program.tick_ns == 0
            || program.tick_ns >= program.ttl_ns
            || program.tick_ns >= program.wait_ns
            || program.ttl_ns > MAX_TIME
            || program.wait_ns > MAX_TIME
            || run.starts_ns >= run.deadline_ns
            || run.deadline_ns > MAX_TIME
            || run.initial.is_empty()
            || run.key.generation == 0
            || ![
                run.id,
                run.writer,
                run.key.resource,
                run.key.task,
                run.clock,
                run.context,
            ]
            .iter()
            .all(Id::valid)
        {
            return Err(Error::InvalidProfile);
        }
        for (i, node) in program.nodes.iter().enumerate() {
            let valid = match *node {
                Node::If { input, yes, no, .. } => {
                    input < program.inputs && yes > i && yes < n && no > i && no < n
                }
                Node::Call { action, pass, fail } => {
                    action < program.actions.len() && pass < n && fail < n
                }
                Node::Ask | Node::Finish => true,
            };
            if !valid {
                return Err(Error::InvalidProfile);
            }
        }
        for action in program.actions {
            if !action.primitive.valid(program.inputs, run.initial.len())
                || !action.criterion.valid()
                || action.execution.is_empty()
                || action.outcome.is_empty()
            {
                return Err(Error::InvalidProfile);
            }
            let tests = action.execution.iter().chain(action.outcome);
            for (i, t) in tests.clone().enumerate() {
                if !t.source.valid()
                    || !t.unit.valid()
                    || t.source == run.writer
                    || t.min > t.max
                    || tests.clone().take(i).any(|other| other.source == t.source)
                {
                    return Err(Error::InvalidProfile);
                }
            }
        }
        Ok(Self {
            program,
            now: run.starts_ns,
            since: run.starts_ns,
            run,
            originals,
            used: 0,
            state: State::Ready,
            pc: 0,
            calls: 0,
            sample: 0,
            pending: None,
        })
    }

    pub fn state(&self) -> State {
        self.state
    }

    pub fn calls(&self) -> u32 {
        self.calls
    }

    /// Last dispatched command, never an estimate of physical position.
    pub fn previous(&self) -> &S::Array<i32> {
        &self.run.initial
    }

    pub fn advance(&mut self, at_ns: u64, event: Event<'_, S>) -> Step<S> {
        self.advance_with(at_ns, event, |_| {})
    }

    /// Visit the node indices traversed by one input frame. The observer
    /// should use bounded storage and never block the control loop.
    pub fn advance_with(
        &mut self,
        at_ns: u64,
        event: Event<'_, S>,
        visit: impl FnMut(usize),
    ) -> Step<S> {
        let mut findings = None;
        let decision = self
            .process(at_ns, event, visit, &mut findings)
            .unwrap_or_else(|reason| {
                self.state = State::Ask;
                self.pending = None;
                Decision::Ask(reason)
            });
        Step { decision, findings }
    }

    fn process(
        &mut self,
        now: u64,
        event: Event<'_, S>,
        visit: impl FnMut(usize),
        findings: &mut Option<Findings>,
    ) -> Result<Decision<S>, Reason> {
        if matches!(self.state, State::Ask | State::Finish) {
            return Ok(Decision::Ignored);
        }
        if !(self.now..=MAX_TIME).contains(&now) {
            return Err(Reason::Clock);
        }
        self.now = now;
        if matches!(event, Event::Stop) {
            return Err(Reason::Stopped);
        }
        if now >= self.run.deadline_ns {
            return Err(Reason::Deadline);
        }
        if let Some(p) = &self.pending {
            if now + self.program.tick_ns >= p.expires_ns {
                return Err(Reason::Window);
            }
        } else if now >= self.since + self.program.wait_ns {
            return Err(Reason::Timeout);
        }
        match (self.state, event) {
            (_, Event::Tick) => Ok(Decision::Idle),
            (State::Ready, Event::Sense(frame)) => self.sense(frame, visit),
            (State::Proposed, Event::Written(receipt)) => {
                let (run, w) = receipt.ok_or(Reason::Mismatch)?;
                let p = self.pending.take().ok_or(Reason::Order)?;
                if run != self.run.id
                    || w.key != self.run.key
                    || w.seq != p.seq
                    || w.starts_ns != now
                    || w.ends_ns != now + self.program.tick_ns
                    || w.values != p.values
                {
                    return Err(Reason::Mismatch);
                }
                self.run.initial = p.values;
                self.since = w.ends_ns;
                self.state = State::Written;
                Ok(Decision::Wait)
            }
            (State::Written, Event::Effect(report)) => {
                self.effect(report.ok_or(Reason::Mismatch)?, findings)
            }
            _ => Err(Reason::Order),
        }
    }

    /// Return the conservative time-to-live bound of the original sample.
    fn fresh(&self, stamp: Stamp) -> Result<u64, Reason> {
        let lower = stamp
            .sampled_ns
            .checked_sub(stamp.error_ns)
            .ok_or(Reason::Sample)?;
        if stamp.clock != self.run.clock
            || stamp.context != self.run.context
            || lower < self.since
            || stamp.sampled_ns > self.now
            || stamp.error_ns > self.now - stamp.sampled_ns
            || self.now >= lower + self.program.ttl_ns
        {
            return Err(Reason::Sample);
        }
        Ok(lower + self.program.ttl_ns)
    }

    fn finish(&mut self) -> Decision<S> {
        self.state = State::Finish;
        Decision::Finish
    }

    fn sense(
        &mut self,
        frame: &Observe<S>,
        mut visit: impl FnMut(usize),
    ) -> Result<Decision<S>, Reason> {
        let valid_until = self.fresh(frame.stamp)?;
        if frame.sample <= self.sample || frame.values.len() != self.program.inputs {
            return Err(Reason::Sample);
        }
        if !frame.clear {
            return Err(Reason::Blocked);
        }
        // Fail closed if the host unwinds through an observer or primitive.
        self.state = State::Ask;
        let mut pc = self.pc;
        let action = loop {
            visit(pc);
            match self.program.nodes[pc] {
                Node::If {
                    input,
                    at_least,
                    yes,
                    no,
                } => {
                    pc = if frame.values.as_slice()[input] >= at_least {
                        yes
                    } else {
                        no
                    };
                }
                Node::Call { action, .. } => break action,
                Node::Ask => return Err(Reason::Rule),
                Node::Finish => return Ok(self.finish()),
            }
        };
        if self.calls >= self.program.limit {
            return Err(Reason::Limit);
        }
        let expires_ns = valid_until
            .min(self.run.deadline_ns)
            .min(self.since + self.program.wait_ns);
        if self.now + self.program.tick_ns >= expires_ns {
            return Err(Reason::Window);
        }
        let values = self.program.actions[action]
            .primitive
            .propose(self.previous(), frame)
            .map_err(|_| Reason::Primitive)?;
        if values.len() != self.previous().len() {
            return Err(Reason::Primitive);
        }
        self.pc = pc;
        self.calls += 1;
        self.sample = frame.sample;
        let proposal = Proposal {
            seq: self.calls,
            sample: self.sample,
            expires_ns,
            values,
        };
        self.pending = Some(proposal.clone());
        self.state = State::Proposed;
        Ok(Decision::Call { action, proposal })
    }

    fn effect(
        &mut self,
        report: Evidence<'_>,
        findings: &mut Option<Findings>,
    ) -> Result<Decision<S>, Reason> {
        let Node::Call { action, pass, fail } = self.program.nodes[self.pc] else {
            return Err(Reason::Order);
        };
        let a = &self.program.actions[action];
        if report.run != self.run.id
            || report.key != self.run.key
            || report.seq != self.calls
            || report.criterion != a.criterion
            || report.readings.len() != a.execution.len() + a.outcome.len()
        {
            return Err(Reason::Mismatch);
        }
        for (test, reading) in a.execution.iter().chain(a.outcome).zip(report.readings) {
            let Some(r) = reading else { continue };
            if r.source != test.source
                || r.unit != test.unit
                || self.originals[..self.used].contains(&r.proof)
            {
                return Err(Reason::Mismatch);
            }
            *self.originals.get_mut(self.used).ok_or(Reason::Capacity)? = r.proof;
            self.used += 1;
        }
        for r in report.readings.iter().flatten() {
            self.fresh(r.stamp)?;
        }
        let (execution, outcome) = report.readings.split_at(a.execution.len());
        let execution = evaluate(a.execution, execution);
        let outcome = evaluate(a.outcome, outcome);
        *findings = Some(Findings { execution, outcome });
        use Finding::*;
        self.pc = match (execution, outcome) {
            (Conflict, _) | (_, Conflict) => return Err(Reason::Conflict),
            (Fail, _) => return Err(Reason::Unexecuted),
            (Unknown, _) | (_, Unknown) => return Err(Reason::Unknown),
            (Pass, Pass) => pass,
            (Pass, Fail) => fail,
        };
        match self.program.nodes[self.pc] {
            Node::Ask => Err(Reason::Rule),
            Node::Finish => Ok(self.finish()),
            _ => {
                self.state = State::Ready;
                self.since = self.now;
                Ok(Decision::Next(self.pc))
            }
        }
    }
}

fn evaluate(tests: &[Test], readings: &[Option<Reading>]) -> Finding {
    let (mut inside, mut outside, mut missing) = (false, false, false);
    for (test, reading) in tests.iter().zip(readings) {
        match reading {
            None => missing = true,
            Some(r) if (test.min..=test.max).contains(&r.value) => inside = true,
            Some(_) => outside = true,
        }
    }
    match (inside, outside, missing) {
        (true, true, _) => Finding::Conflict,
        (_, _, true) => Finding::Unknown,
        (true, _, _) => Finding::Pass,
        _ => Finding::Fail,
    }
}
