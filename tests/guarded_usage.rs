//! Direct Use 2 checks against caller-owned slots, independent of the wire adapters.
use weftlark::usage::*;
use weftlark::{Grade, Id, MAX_TIME};

fn window() -> Window {
    Window {
        intent: [1; 32],
        accepted_ns: 10,
        expires_ns: 90,
        deadline_ns: 100,
        plan_until_ns: 100,
        tick_ns: 2,
        watch_ns: 10,
    }
}

fn check(at_ns: u64, cost: u64) -> Check {
    Check {
        at_ns,
        current: Some(window().intent),
        authority: Grade::Pass,
        bound_ns: Some(cost),
    }
}

fn rules() -> [Requirement; 1] {
    [Requirement::new(
        Id::new("space").unwrap(),
        true,
        [2; 32],
        80,
    )]
}

fn frame(_: Id) -> Option<Fact> {
    Some(Fact {
        sample: 1,
        evidence: [3; 32],
        mapping: Some([2; 32]),
        lower_ns: 10,
        upper_ns: 10,
        arrived_ns: 10,
        until_ns: 90,
        state: Grade::Pass,
    })
}

fn guard(name: &str, mode: GuardMode) -> Guard {
    Guard {
        name: Id::new(name).unwrap(),
        intent: window().intent,
        seal: [name.as_bytes()[0]; 32],
        since_ns: window().accepted_ns,
        mode,
    }
}

fn authority() -> Guard {
    guard("authority", GuardMode::Interlock)
}

fn proof(id: Id, now: u64) -> GuardEvidence {
    GuardEvidence {
        basis: GuardBasis::Monitor,
        coverage: Coverage {
            seal: [id.as_str().as_bytes()[0]; 32],
            from_ns: window().accepted_ns,
            through_ns: now,
            intact: Grade::Pass,
        },
        protected_until_ns: Some(now + 2),
    }
}

fn written() -> Option<Actual> {
    Some(Actual {
        intent: window().intent,
        at_ns: Some(21),
        written: true,
        intact: Grade::Pass,
    })
}

#[test]
fn rejects_incomplete_or_ambiguous_guard_installations() {
    let invalid = |guards: &[Guard]| GuardedAttempt::new(window(), &mut rules(), guards).is_none();
    assert!(invalid(&[]));
    assert!(invalid(&[guard("clock", GuardMode::Invariant)]));
    assert!(invalid(&[guard("authority", GuardMode::Invariant)]));
    assert!(invalid(&[Guard {
        since_ns: 11,
        ..authority()
    }]));
    assert!(invalid(&[Guard {
        intent: [9; 32],
        ..authority()
    }]));
    assert!(invalid(&[
        authority(),
        Guard {
            name: Id::default(),
            ..guard("clock", GuardMode::Atomic)
        }
    ]));
    assert!(invalid(&[
        authority(),
        Guard {
            since_ns: 90,
            ..guard("clock", GuardMode::Atomic)
        }
    ]));
    assert!(invalid(&[
        authority(),
        Guard {
            seal: [9; 32],
            ..authority()
        }
    ]));
    assert!(invalid(&[authority(), guard("aux", GuardMode::Atomic)])); // same seal
    assert!(invalid(&[guard("clock", GuardMode::Atomic), authority()])); // descending names
}

#[test]
fn prospective_coverage_never_wraps_around_the_clock_limit() {
    assert!(GuardMode::Atomic.covers(MAX_TIME, 0, None));
    assert!(!GuardMode::Atomic.covers(MAX_TIME + 1, 0, None));
    for mode in [GuardMode::Interlock, GuardMode::Invariant] {
        assert!(mode.covers(MAX_TIME - 2, 1, Some(MAX_TIME)));
        assert!(!mode.covers(MAX_TIME - 1, 1, Some(MAX_TIME)));
        assert!(!mode.covers(MAX_TIME, MAX_TIME, Some(MAX_TIME)));
        assert!(!mode.covers(1, u64::MAX, Some(2)));
        assert!(!mode.covers(u64::MAX, 1, Some(2)));
        assert!(!mode.covers(0, 1, Some(MAX_TIME + 1)));
    }
}

#[test]
fn a_monitor_observation_and_a_future_guarantee_are_separate() {
    use GuardMode::*;
    for (mode, cost, end, result) in [
        (Atomic, 0, None, "ok"),
        (Atomic, 1, None, "guard_uncovered"),
        (Atomic, 0, Some(21), "guard_uncovered"),
        (Interlock, 0, None, "guard_uncovered"),
        (Interlock, 0, Some(20), "guard_uncovered"),
        (Interlock, 1, Some(22), "ok"),
        (Invariant, 1, Some(21), "guard_uncovered"),
        (Invariant, 1, Some(22), "ok"),
    ] {
        let guards = [authority(), guard("clock", mode)];
        let mut slots = rules();
        let mut a = GuardedAttempt::new(window(), &mut slots, &guards).unwrap();
        let verdict = a.first(
            check(20, cost),
            |id| {
                let mut p = proof(id, 20);
                if id == guards[1].name {
                    p.protected_until_ns = end;
                }
                Some(p)
            },
            frame,
        );
        assert_eq!(verdict.reason, result);
        assert_eq!(verdict.next_ns, (result == "ok").then_some(30));
    }
}

#[test]
fn fail_beats_unknown_and_evidence_cannot_move_between_ports() {
    let guards = [
        authority(),
        guard("clock", GuardMode::Invariant),
        guard("view", GuardMode::Interlock),
    ];
    let mut slots = rules();
    let mut a = GuardedAttempt::new(window(), &mut slots, &guards).unwrap();
    let decision = a.first(
        check(20, 1),
        |id| {
            if id == guards[0].name {
                return None;
            }
            let mut p = proof(guards[2].name, 20);
            if id == guards[2].name {
                p.coverage.intact = Grade::Fail;
            }
            Some(p)
        },
        |_| panic!("failed guards must stop before facts"),
    );
    assert_eq!(decision.verdict, Grade::Fail);
    assert_eq!(decision.reason, "guard_changed");
    assert_eq!(decision.condition, Some(guards[1].name));
    assert_eq!(a.first(check(20, 1), |_| None, frame).reason, "inactive");
    assert_eq!(
        a.record(written()),
        Report {
            state: "written",
            reason: "denied"
        }
    );
}

#[test]
fn watch_requires_the_original_span_and_latches_even_an_unknown() {
    use GuardBasis::*;
    let guards = [authority()];
    for (basis, start, end, expected) in [
        (Monitor, 10, 26, "guard_gap"),
        (Monitor, 10, 28, "guard_gap"),
        (Monitor, 21, 27, "guard_gap"),
        (Directory, 10, 27, "guard_indirect"),
    ] {
        let mut slots = rules();
        let mut a = GuardedAttempt::new(window(), &mut slots, &guards).unwrap();
        assert_eq!(
            a.first(check(20, 1), |id| Some(proof(id, 20)), frame)
                .reason,
            "ok"
        );
        assert_eq!(a.record(written()).reason, "confirmed");
        let d = a.watch(
            check(27, 1),
            |id| {
                let mut p = proof(id, 27);
                p.coverage.from_ns = start;
                p.coverage.through_ns = end;
                p.basis = basis;
                Some(p)
            },
            frame,
        );
        assert_eq!(
            (d.verdict, d.reason, d.next_ns),
            (Grade::Unknown, expected, None)
        );
        assert_eq!(
            a.watch(check(28, 1), |id| Some(proof(id, 28)), frame)
                .reason,
            "inactive"
        );
    }
}

#[test]
fn a_guard_cannot_extend_the_grant_or_override_a_stale_fact() {
    let guards = [authority()];
    let mut slots = rules();
    let mut a = GuardedAttempt::new(window(), &mut slots, &guards).unwrap();
    assert_eq!(
        a.first(
            check(87, 1),
            |_| panic!("too late even before guards"),
            frame
        )
        .reason,
        "expired"
    );
    let mut b = GuardedAttempt::new(window(), &mut slots, &guards).unwrap();
    let d = b.first(
        check(20, 1),
        |id| Some(proof(id, 20)),
        |id| {
            Some(Fact {
                until_ns: 23,
                ..frame(id).unwrap()
            })
        },
    );
    assert_eq!(d.reason, "stale");
    assert_eq!(d.condition.unwrap().as_str(), "space");
}
