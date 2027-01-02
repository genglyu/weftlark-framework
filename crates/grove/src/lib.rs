//! Weftlark Grove (枝境). A logical clock and an agenda for isolated experiments.
//!
//! A world owns its private state. Policy callbacks receive only its declared
//! view. Results (including the trace) belong to the evaluator, never to an
//! actuator. These interfaces separate responsibilities, not address spaces.
//! Host code must isolate untrusted plugins and bound each callback separately.
#![forbid(unsafe_code)]

use std::collections::BTreeMap;
use weftlark::Id;

pub mod abstraction;
pub mod empirical;
pub mod practice;

/// Inclusive final tick. Both processed events and simultaneous pending work
/// have independent limits, including events scheduled at the current tick.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Limits {
    pub through: u64,
    pub events: usize,
    pub pending: usize,
}

/// Lexicographic order. Worlds choose phase meanings, e.g. release before claim.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Stamp {
    pub tick: u64,
    pub phase: u32,
    pub serial: u64,
}

/// Lack of a simulation result. Never convert a stopped run into a failed task.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Stop {
    Empty,
    Horizon,
    EventLimit,
    PendingLimit,
    Retrograde,
    Overflow,
}

#[derive(Clone)]
pub struct Agenda<E> {
    queue: BTreeMap<Stamp, E>,
    now: Option<Stamp>,
    serial: u64,
    pending: usize,
    fault: Option<Stop>,
}

impl<E> Agenda<E> {
    /// During setup the logical clock is zero. The engine owns clock advances.
    pub fn tick(&self) -> u64 {
        self.now.map_or(0, |s| s.tick)
    }

    /// A scheduling error latches even if the plugin subsequently reports success.
    pub fn at(&mut self, tick: u64, phase: u32, event: E) {
        if self.fault.is_some() {
            return;
        }
        let key = Stamp {
            tick,
            phase,
            serial: self.serial,
        };
        if self.now.is_some_and(|s| key <= s) {
            self.fault = Some(Stop::Retrograde);
        } else if self.queue.len() >= self.pending {
            self.fault = Some(Stop::PendingLimit);
        } else if let Some(next) = self.serial.checked_add(1) {
            self.serial = next;
            self.queue.insert(key, event);
        } else {
            self.fault = Some(Stop::Overflow);
        }
    }

    pub fn after(&mut self, delay: u64, phase: u32, event: E) {
        if let Some(tick) = self.tick().checked_add(delay) {
            self.at(tick, phase, event);
        } else {
            self.fault.get_or_insert(Stop::Overflow);
        }
    }
}

/// Own one instance per branch, including any random stream and hidden scores.
/// A view may identify the agent whose turn it is. Project the view again in
/// the policy closure to compare representations on the same scenario.
pub trait World {
    type Event;
    type View;
    type Action;
    type Output;

    fn start(&mut self, agenda: &mut Agenda<Self::Event>);

    /// `None` is an autonomous environment event. Only a supplied view calls
    /// the policy. Encode any abstention explicitly in `Action`.
    fn observe(&self, at: Stamp, event: &Self::Event) -> Option<Self::View>;

    /// Only a terminal domain verdict returns `Some`. A scheduled action is
    /// not itself a verdict. The evaluator defines what counts as completion.
    fn step(
        &mut self,
        event: Self::Event,
        action: Option<Self::Action>,
        agenda: &mut Agenda<Self::Event>,
    ) -> Option<Self::Output>;
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Run<T> {
    pub outcome: Result<T, Stop>,
    pub trace: Vec<Stamp>,
    pub decisions: usize,
}

/// A suspended branch. It owns the private world, pending event and remaining
/// budgets. A pending view is obtained once. Reading it never advances time.
/// Clone only worlds whose mutable state (including randomness) forks cleanly.
/// Any external policy memory has to be forked by the host at the same point.
#[derive(Clone)]
pub struct Branch<W: World> {
    world: W,
    limits: Limits,
    agenda: Agenda<W::Event>,
    trace: Vec<Stamp>,
    decisions: usize,
    waiting: Option<(Stamp, W::Event, W::View)>,
    result: Option<Result<W::Output, Stop>>,
}

impl<W: World> Branch<W> {
    pub fn new(mut world: W, limits: Limits) -> Self {
        let mut agenda = Agenda {
            queue: BTreeMap::new(),
            now: None,
            serial: 0,
            pending: limits.pending,
            fault: None,
        };
        world.start(&mut agenda);
        let mut run = Self {
            world,
            limits,
            agenda,
            trace: Vec::new(),
            decisions: 0,
            waiting: None,
            result: None,
        };
        run.advance();
        run
    }

    /// For the evaluator. Give the policy the view alone unless the world
    /// explicitly makes the tick and order observable.
    pub fn pending(&self) -> Option<(Stamp, &W::View)> {
        self.waiting.as_ref().map(|(stamp, _, view)| (*stamp, view))
    }

    pub fn outcome(&self) -> Option<&Result<W::Output, Stop>> {
        self.result.as_ref()
    }
    pub fn trace(&self) -> &[Stamp] {
        &self.trace
    }
    pub fn decisions(&self) -> usize {
        self.decisions
    }

    /// Consume one decision and run autonomous events up to the next choice.
    /// True means the choice was submitted, not that the domain accepted it.
    pub fn decide(&mut self, action: W::Action) -> bool {
        let Some((_, event, _)) = self.waiting.take() else {
            return false;
        };
        self.resume(event, action);
        true
    }

    fn resume(&mut self, event: W::Event, action: W::Action) {
        self.decisions += 1;
        self.apply(event, Some(action));
        self.advance();
    }

    fn apply(&mut self, event: W::Event, action: Option<W::Action>) {
        let output = self.world.step(event, action, &mut self.agenda);
        self.result = match self.agenda.fault {
            Some(stop) => Some(Err(stop)),
            None => output.map(Ok),
        };
    }

    fn advance(&mut self) {
        while self.result.is_none() {
            let (at, event) = match self.next_event() {
                Ok(v) => v,
                Err(stop) => {
                    self.result = Some(Err(stop));
                    break;
                }
            };
            self.agenda.now = Some(at);
            self.trace.push(at);
            if let Some(view) = self.world.observe(at, &event) {
                self.waiting = Some((at, event, view));
                return;
            }
            self.apply(event, None);
        }
    }

    fn next_event(&mut self) -> Result<(Stamp, W::Event), Stop> {
        if let Some(stop) = self.agenda.fault {
            return Err(stop);
        }
        let (at, event) = self.agenda.queue.pop_first().ok_or(Stop::Empty)?;
        if at.tick > self.limits.through {
            return Err(Stop::Horizon);
        }
        if self.trace.len() >= self.limits.events {
            return Err(Stop::EventLimit);
        }
        Ok((at, event))
    }

    /// Continue from the current point without requiring a clone or a display.
    pub fn finish(mut self, mut policy: impl FnMut(W::View) -> W::Action) -> Run<W::Output> {
        while let Some((_, event, view)) = self.waiting.take() {
            self.resume(event, policy(view));
        }
        Run {
            outcome: self.result.expect("no pending choice"),
            trace: self.trace,
            decisions: self.decisions,
        }
    }
}

/// Run the branch to an explicit terminal verdict or an inconclusive stop.
/// Trace length is bounded by `limits.events`. No real-time clock is advanced.
/// If the next event is too late and out of budget, `Horizon` takes priority.
pub fn simulate<W: World>(
    world: W,
    limits: Limits,
    policy: impl FnMut(W::View) -> W::Action,
) -> Run<W::Output> {
    Branch::new(world, limits).finish(policy)
}

type Factory<I, V, A, O> = Box<dyn Fn(&I, Limits, &mut dyn FnMut(V) -> A) -> Run<O>>;

/// A host can register different world implementations (even with different
/// event types) at runtime. Revisions coexist. Retired IDs cannot be reused
/// during the lifetime of the catalog. No implicit fallback to a newer model.
pub struct Catalog<I, V, A, O> {
    branches: BTreeMap<String, Option<Factory<I, V, A, O>>>,
}

impl<I, V, A, O> Default for Catalog<I, V, A, O> {
    fn default() -> Self {
        Self {
            branches: BTreeMap::new(),
        }
    }
}

impl<I, V, A, O> Catalog<I, V, A, O> {
    /// Use an immutable identifier bound by the host to code, settings and
    /// dependencies. The factory must create independent state on every call.
    pub fn register<W: World<View = V, Action = A, Output = O>>(
        &mut self,
        revision: &str,
        factory: impl Fn(&I) -> W + 'static,
    ) -> bool {
        if !Id::is_token(revision) || self.branches.contains_key(revision) {
            return false;
        }
        self.branches.insert(
            revision.into(),
            Some(Box::new(move |input, limits, policy| {
                simulate(factory(input), limits, policy)
            })),
        );
        true
    }

    pub fn retire(&mut self, revision: &str) -> bool {
        self.branches
            .get_mut(revision)
            .and_then(Option::take)
            .is_some()
    }

    /// Returns `None` for a missing or retired revision. Record it as unknown.
    pub fn run(
        &self,
        revision: &str,
        input: &I,
        limits: Limits,
        mut policy: impl FnMut(V) -> A,
    ) -> Option<Run<O>> {
        let branch = self.branches.get(revision)?.as_ref()?;
        Some(branch(input, limits, &mut policy))
    }
}
