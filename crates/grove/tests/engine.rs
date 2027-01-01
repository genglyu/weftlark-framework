//! Black-box tests of the logical clock and runtime catalog. No device or clock I/O.
use weftlark::{Error, Event, Grade, Id, Origin, Scope, Source, World as Domain};
use weftlark_grove::abstraction::Objective;
use weftlark_grove::{Agenda, Catalog, Limits, Run, Stamp, Stop, World, simulate};

const LIMITS: Limits = Limits {
    through: 5,
    events: 4,
    pending: 4,
};
const ONE_SLOT: Limits = Limits {
    pending: 1,
    ..LIMITS
};

fn stamp(tick: u64, phase: u32, serial: u64) -> Stamp {
    Stamp {
        tick,
        phase,
        serial,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Seat {
    First,
    Second,
    Third,
}

enum BallotEvent {
    Vote(Seat),
    Count,
}

// Each voter sees only its seat. The evaluator checks an undisclosed answer.
struct Ballot {
    answer: bool,
    unanimous: bool,
}

fn ballot(answer: &bool) -> Ballot {
    Ballot {
        answer: *answer,
        unanimous: true,
    }
}

impl World for Ballot {
    type Event = BallotEvent;
    type View = Seat;
    type Action = Option<bool>; // Explicit abstention is a decision.
    type Output = bool;

    fn start(&mut self, q: &mut Agenda<BallotEvent>) {
        assert_eq!(q.tick(), 0);
        q.at(6, 0, BallotEvent::Vote(Seat::First));
        q.at(5, 2, BallotEvent::Count);
        q.after(5, 1, BallotEvent::Vote(Seat::First));
        q.after(5, 1, BallotEvent::Vote(Seat::Second));
    }

    fn observe(&self, at: Stamp, event: &BallotEvent) -> Option<Seat> {
        assert_eq!(at.tick, 5);
        match event {
            BallotEvent::Vote(seat) => Some(*seat),
            BallotEvent::Count => None,
        }
    }

    fn step(
        &mut self,
        event: BallotEvent,
        action: Option<Option<bool>>,
        q: &mut Agenda<BallotEvent>,
    ) -> Option<bool> {
        assert_eq!(q.tick(), 5);
        match event {
            BallotEvent::Vote(seat) => {
                self.unanimous &= action.expect("missing vote") == Some(self.answer);
                if seat == Seat::First {
                    q.after(0, 1, BallotEvent::Vote(Seat::Third));
                }
                None
            }
            BallotEvent::Count => {
                assert_eq!(action, None);
                Some(self.unanimous)
            }
        }
    }
}

// A second world uses a different event type and can schedule its own next step.
struct Probe<T>(fn(&mut Agenda<()>, Option<bool>) -> Option<T>);

impl<T> World for Probe<T> {
    type Event = ();
    type View = Seat;
    type Action = Option<bool>;
    type Output = T;

    fn start(&mut self, q: &mut Agenda<()>) {
        q.at(1, 1, ());
    }

    fn observe(&self, _: Stamp, _: &()) -> Option<Seat> {
        Some(Seat::First)
    }

    fn step(&mut self, (): (), action: Option<Option<bool>>, q: &mut Agenda<()>) -> Option<T> {
        (self.0)(q, action.expect("missing decision"))
    }
}

#[test]
fn current_phase_appends_fifo_before_count_and_only_voters_receive_views() {
    for answer in [false, true] {
        let mut seen = Vec::new();
        let run = simulate(ballot(&answer), LIMITS, |seat| {
            seen.push(seat);
            Some(true)
        });
        assert_eq!(seen, [Seat::First, Seat::Second, Seat::Third]);
        assert_eq!(run.decisions, 3);
        assert_eq!(run.outcome, Ok(answer));
        assert_eq!(
            run.trace,
            [
                stamp(5, 1, 2),
                stamp(5, 1, 3),
                stamp(5, 1, 4),
                stamp(5, 2, 1)
            ]
        );
    }
    // Another vote would fit both bounds. Counting has already ended the run.
    let longer = Limits {
        through: 6,
        events: 5,
        ..LIMITS
    };
    let abstain = simulate(ballot(&true), longer, |seat| {
        (seat != Seat::Second).then_some(true)
    });
    assert_eq!(abstain.decisions, 3);
    assert_eq!(abstain.outcome, Ok(false));
}

#[test]
fn catalog_pins_world_factories_and_starts_fresh_for_each_policy() {
    let mut catalog = Catalog::default();
    let single = |_: &bool| Probe(|_, vote| vote);
    for invalid in ["", "two words", "a/b", "@1", "v\n1"] {
        assert!(!catalog.register(invalid, ballot));
    }
    assert!(!catalog.retire("poll.1"));
    assert!(catalog.register("poll.1", ballot));
    assert!(catalog.register("poll.2", single));
    assert!(!catalog.register("poll.1", single));

    let yes = |_: Seat| Some(true);
    let first = catalog.run("poll.1", &false, LIMITS, yes).unwrap();
    assert_eq!(first.outcome, Ok(false));
    assert_eq!(
        catalog.run("poll.1", &true, LIMITS, yes).unwrap().outcome,
        Ok(true)
    );
    let changed = catalog
        .run("poll.1", &false, LIMITS, |_| Some(false))
        .unwrap();
    assert_eq!(changed.outcome, Ok(true));
    assert_eq!(catalog.run("poll.1", &false, LIMITS, yes), Some(first));
    let second = catalog.run("poll.2", &false, LIMITS, yes).unwrap();
    assert_eq!(second.outcome, Ok(true));
    assert_eq!(second.trace, [stamp(1, 1, 0)]);
    let unfinished = catalog.run("poll.2", &false, LIMITS, |_| None).unwrap();
    assert_eq!(unfinished.outcome, Err(Stop::Empty));

    assert!(catalog.retire("poll.1"));
    assert!(!catalog.retire("poll.1"));
    assert!(!catalog.register("poll.1", ballot));
    assert!(!catalog.register("poll.1", single));
    for revision in ["poll.1", "poll"] {
        assert_eq!(
            catalog.run(revision, &false, LIMITS, |_| unreachable!()),
            None
        );
    }
    assert_eq!(catalog.run("poll.2", &false, LIMITS, yes), Some(second));
}

#[test]
fn setup_faults_and_limits_never_dispatch_the_first_view() {
    let check = |limits, stop| {
        let run = simulate(ballot(&true), limits, |_| unreachable!());
        assert_eq!(
            run,
            Run {
                outcome: Err(stop),
                trace: vec![],
                decisions: 0
            }
        );
    };
    for pending in [0, 3] {
        check(Limits { pending, ..LIMITS }, Stop::PendingLimit);
    }
    check(
        Limits {
            through: 4,
            ..LIMITS
        },
        Stop::Horizon,
    );
    check(
        Limits {
            events: 0,
            ..LIMITS
        },
        Stop::EventLimit,
    );
}

#[test]
fn an_event_budget_also_bounds_zero_delay_work_with_one_pending_slot() {
    let loopback = Probe::<bool>(|q, _| {
        q.after(0, 1, ());
        None
    });
    let run = simulate(loopback, ONE_SLOT, |_| Some(true));
    assert_eq!(run.outcome, Err(Stop::EventLimit));
    assert_eq!(run.decisions, 4);
    assert_eq!(
        run.trace,
        (0..4).map(|s| stamp(1, 1, s)).collect::<Vec<_>>()
    );
}

#[test]
fn scheduling_faults_override_a_terminal_result_and_preserve_the_first_error() {
    let backdated = Probe(|q, vote| {
        q.at(0, u32::MAX, ());
        q.after(u64::MAX, 1, ());
        vote
    });
    let earlier_phase = Probe(|q, vote| {
        q.after(0, 0, ());
        vote
    });
    let overflow = Probe(|q, vote| {
        q.after(u64::MAX, 1, ());
        q.at(0, 0, ());
        vote
    });
    let full = Probe(|q, vote| {
        q.after(0, 1, ());
        q.after(0, 1, ());
        vote
    });
    for (probe, stop) in [
        (backdated, Stop::Retrograde),
        (earlier_phase, Stop::Retrograde),
        (overflow, Stop::Overflow),
        (full, Stop::PendingLimit),
    ] {
        let run = simulate(probe, ONE_SLOT, |_| Some(true));
        assert_eq!(run.outcome, Err(stop));
        assert_eq!(run.trace, [stamp(1, 1, 0)]);
        assert_eq!(run.decisions, 1);
    }
}

#[test]
fn a_later_tick_can_restart_phase_zero_at_the_inclusive_horizon() {
    let delayed = || {
        Probe(|q, vote| {
            if q.tick() == 1 {
                q.after(u64::MAX - 1, 0, ());
                return None;
            }
            vote
        })
    };
    let cut = simulate(delayed(), LIMITS, |_| Some(true));
    assert_eq!(cut.outcome, Err(Stop::Horizon));
    assert_eq!(cut.decisions, 1);
    assert_eq!(cut.trace, [stamp(1, 1, 0)]);
    let limits = Limits {
        through: u64::MAX,
        ..LIMITS
    };
    let run = simulate(delayed(), limits, |_| Some(true));
    assert_eq!(run.outcome, Ok(true));
    assert_eq!(run.trace, [stamp(1, 1, 0), stamp(u64::MAX, 0, 1)]);
}

#[test]
fn a_simulated_commit_still_requires_receiver_scope_checks() {
    // Host-side check even if an evaluator returns a well-formed commit as data.
    let branch = Probe::<Event>(|_, vote| vote.map(|_| Event::Commit(1)));
    let commit = simulate(branch, LIMITS, |_| Some(true)).outcome.unwrap();
    let run = Id::new("trial.1").unwrap();
    let trial = Scope::new(Domain::Simulation, run).unwrap();
    let next = Scope::new(Domain::Simulation, Id::new("trial.2").unwrap()).unwrap();
    let live = Scope::new(Domain::Physical, run).unwrap();
    for source in [Source::Forecast, Source::Truth, Source::Replay] {
        let from = Origin {
            world: Domain::Simulation,
            run,
            source,
        };
        assert_eq!(trial.check(from, &commit), Err(Error::WrongSource));
        assert_eq!(next.check(from, &commit), Err(Error::WrongRun));
        assert_eq!(live.check(from, &commit), Err(Error::WrongWorld));
    }
}

// Evaluate a complete menu by stable sorting. Replacing all missing alternatives
// with extremes bounds every possible rank of each observed value.
fn completed_menu(row: &[Option<i8>], goal: Objective<i8>, fill: i8) -> Vec<bool> {
    let values: Vec<_> = row.iter().map(|x| x.unwrap_or(fill)).collect();
    let mut order: Vec<_> = (0..row.len()).collect();
    order.sort_by_key(|&i| values[i]);
    (0..row.len())
        .map(|i| match goal {
            Objective::AtMost(limit) => values[i] <= limit,
            Objective::AnyMinimum => values[i] == values[order[0]],
            Objective::FirstMinimum => i == order[0],
        })
        .collect()
}

#[test]
fn exhaustive_objectives_distinguish_a_refuted_rank_from_an_unobserved_one() {
    use Objective::{AnyMinimum, AtMost, FirstMinimum};

    let entries = [None, Some(-1), Some(0), Some(1)];
    for width in 0..=5 {
        for mut code in 0..entries.len().pow(width) {
            let row: Vec<_> = (0..width)
                .map(|_| {
                    let entry = entries[code % entries.len()];
                    code /= entries.len();
                    entry
                })
                .collect();
            for goal in [AtMost(-1), AtMost(0), AtMost(1), AnyMinimum, FirstMinimum] {
                let worst = completed_menu(&row, goal, -2);
                let best = completed_menu(&row, goal, 2);
                let expected: Vec<_> = (0..row.len())
                    .map(|i| {
                        if row[i].is_none() || worst[i] != best[i] {
                            Grade::Unknown
                        } else if best[i] {
                            Grade::Pass
                        } else {
                            Grade::Fail
                        }
                    })
                    .collect();
                assert_eq!(goal.grades(&row), expected, "{goal:?} {row:?}");
            }
        }
    }
}
