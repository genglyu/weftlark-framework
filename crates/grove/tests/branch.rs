//! Black-box checks for suspending and forking a Grove run.
use std::cell::Cell;
use weftlark_grove::{Agenda, Branch, Limits, Run, Stamp, Stop, World, simulate};

const LIMITS: Limits = Limits {
    through: 3,
    events: 5,
    pending: 2,
};

const fn stamp(tick: u64, phase: u32, serial: u64) -> Stamp {
    Stamp {
        tick,
        phase,
        serial,
    }
}

// The judge is queued first. Each arrival schedules a choice at its own tick.
const TRACE: [Stamp; 5] = [
    stamp(1, 0, 1),
    stamp(1, 1, 2),
    stamp(2, 0, 3),
    stamp(2, 1, 4),
    stamp(3, 0, 0),
];

#[derive(Clone)]
enum Event {
    Arrive,
    Choose,
    Judge,
}

#[derive(Clone)]
struct Route<'a> {
    target: [bool; 2],
    turns: Vec<Option<bool>>,
    // Test instrumentation only. The world never uses this to make decisions.
    observations: &'a Cell<usize>,
}

impl World for Route<'_> {
    type Event = Event;
    type View = Vec<Option<bool>>;
    type Action = Option<bool>;
    type Output = bool;

    fn start(&mut self, q: &mut Agenda<Event>) {
        q.at(3, 0, Event::Judge);
        q.at(1, 0, Event::Arrive);
    }

    fn observe(&self, _: Stamp, event: &Event) -> Option<Self::View> {
        self.observations.set(self.observations.get() + 1);
        matches!(event, Event::Choose).then(|| self.turns.clone())
    }

    fn step(
        &mut self,
        event: Event,
        action: Option<Self::Action>,
        q: &mut Agenda<Event>,
    ) -> Option<bool> {
        assert_eq!(action.is_some(), matches!(event, Event::Choose));
        match event {
            Event::Arrive => q.after(0, 1, Event::Choose),
            Event::Choose => {
                self.turns.push(action.unwrap());
                if self.turns.len() == 1 {
                    q.after(1, 0, Event::Arrive);
                }
            }
            Event::Judge => return Some(self.turns == self.target.map(Some)),
        }
        None
    }
}

#[test]
fn forks_reuse_the_pending_view_and_keep_their_own_decisions() {
    let observations = Cell::new(0);
    let mut route = Branch::new(
        Route {
            target: [false, true],
            turns: vec![],
            observations: &observations,
        },
        LIMITS,
    );
    assert_eq!(route.pending(), Some((TRACE[1], &vec![])));
    assert_eq!(route.trace(), &TRACE[..2]);
    assert_eq!(route.decisions(), 0);
    assert!(route.decide(Some(false)));
    let mut sibling = route.clone();
    for branch in [&route, &sibling] {
        assert_eq!(branch.pending(), Some((TRACE[3], &vec![Some(false)])));
        assert_eq!(branch.trace(), &TRACE[..4]);
        assert_eq!(branch.decisions(), 1);
        assert_eq!(branch.outcome(), None);
    }
    assert_eq!(observations.get(), 4);

    // Abstention is an explicit choice. Finishing one child leaves the other waiting.
    assert!(sibling.decide(None));
    assert_eq!(sibling.outcome(), Some(&Ok(false)));
    assert_eq!(sibling.decisions(), 2);
    assert_eq!(sibling.trace(), TRACE);
    assert_eq!(sibling.pending(), None);
    assert!(!sibling.decide(Some(true)));
    assert_eq!(route.pending(), Some((TRACE[3], &vec![Some(false)])));
    let run = route.finish(|seen| {
        assert_eq!(seen, [Some(false)]);
        Some(true)
    });
    assert_eq!(run.outcome, Ok(true));
    assert_eq!(run.trace, TRACE);
    assert_eq!(run.decisions, 2);
    assert_eq!(observations.get(), 6);
}

#[test]
fn cloned_prefixes_and_batch_runs_obey_the_same_independent_bounds() {
    for through in 0..=3 {
        for events in 0..=5 {
            for pending in 0..=2 {
                for last in [false, true] {
                    check_route(
                        Limits {
                            through,
                            events,
                            pending,
                        },
                        last,
                    );
                }
            }
        }
    }
}

fn check_route(limits: Limits, last: bool) {
    // Only the judge knows the correct route. Both hidden targets give the
    // same policy inputs, including when the evaluator forks after each turn.
    let observations = Cell::new(0);
    let route = Route {
        target: [false, last],
        turns: vec![],
        observations: &observations,
    };
    let policy = |seen: &[Option<bool>]| match seen {
        [] => Some(false),
        [Some(false)] => Some(true),
        _ => panic!("unexpected view {seen:?}"),
    };
    let mut branch = Branch::new(route.clone(), limits);
    while let Some((at, seen)) = branch.pending() {
        assert_eq!(at, TRACE[2 * branch.decisions() + 1]);
        let mut next = branch.clone();
        assert!(next.decide(policy(seen)));
        branch = next;
    }
    // Compute the admissible prefix directly from the hand-written schedule.
    let on_time = TRACE.partition_point(|s| s.tick <= limits.through);
    let (count, outcome) = if limits.pending < 2 {
        (0, Err(Stop::PendingLimit))
    } else if limits.events < on_time {
        (limits.events, Err(Stop::EventLimit))
    } else if on_time < TRACE.len() {
        (on_time, Err(Stop::Horizon))
    } else {
        (TRACE.len(), Ok(last))
    };
    let expected = Run {
        trace: TRACE[..count].to_vec(),
        decisions: count / 2,
        outcome,
    };
    assert_eq!(observations.get(), count);
    assert!(!branch.decide(None));
    assert_eq!(branch.outcome(), Some(&outcome));
    assert_eq!(branch.finish(|_| unreachable!()), expected, "{limits:?}");
    let batch = simulate(route, limits, |seen| policy(&seen));
    assert_eq!(batch, expected, "{limits:?}");
    assert_eq!(observations.get(), count * 2);
}

// No Clone bound is needed for a world or a view when no fork is requested.
type Probe = fn(&mut Agenda<()>) -> Option<bool>;
struct Single(Option<Probe>);
struct Prompt;

impl World for Single {
    type Event = ();
    type View = Prompt;
    type Action = Probe;
    type Output = bool;

    fn start(&mut self, q: &mut Agenda<()>) {
        q.at(1, 1, ());
    }

    fn observe(&self, _: Stamp, _: &()) -> Option<Prompt> {
        self.0.is_none().then_some(Prompt)
    }

    fn step(&mut self, (): (), action: Option<Probe>, q: &mut Agenda<()>) -> Option<bool> {
        assert_eq!(action.is_some(), self.0.is_none());
        self.0.or(action).unwrap()(q)
    }
}

#[test]
fn automatic_and_submitted_steps_latch_faults_even_with_a_verdict() {
    let check = |probe: Probe, expected| {
        for automatic in [false, true] {
            let mut branch = Branch::new(Single(automatic.then_some(probe)), LIMITS);
            assert_eq!(branch.decide(probe), !automatic);
            assert!(branch.pending().is_none());
            assert!(!branch.decide(|_| unreachable!()));
            assert_eq!(branch.trace(), &[stamp(1, 1, 0)]);
            assert_eq!(branch.decisions(), usize::from(!automatic));
            assert_eq!(branch.outcome(), Some(&expected));
        }
    };
    check(|_| Some(false), Ok(false));
    check(|_| None, Err(Stop::Empty));
    check(
        |q| {
            q.after(0, 0, ());
            q.after(u64::MAX, 1, ());
            Some(true)
        },
        Err(Stop::Retrograde),
    );
    check(
        |q| {
            q.after(u64::MAX, 1, ());
            Some(true)
        },
        Err(Stop::Overflow),
    );
    check(
        |q| {
            for _ in 0..=LIMITS.pending {
                q.after(0, 1, ());
            }
            Some(true)
        },
        Err(Stop::PendingLimit),
    );
}
