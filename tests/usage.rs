//! Direct checks of the no_std first-use interface, independent of the JSON peer.
use weftlark::usage::*;
use weftlark::{Grade, Id};

fn window() -> Window {
    Window {
        intent: [1; 32],
        accepted_ns: 0,
        expires_ns: 80_000_000,
        deadline_ns: 90_000_000,
        plan_until_ns: 100_000_000,
        tick_ns: 1_000_000,
        watch_ns: 10_000_000,
    }
}

fn check(at_ns: u64) -> Check {
    Check {
        at_ns,
        current: Some([1; 32]),
        authority: Grade::Pass,
        bound_ns: Some(0),
    }
}

fn rules() -> [Requirement; 2] {
    [
        Requirement::new(Id::new("pose").unwrap(), false, [2; 32], 90_000_000),
        Requirement::new(Id::new("space").unwrap(), true, [2; 32], 70_000_000),
    ]
}

fn frame(key: Id) -> Option<Fact> {
    Some(Fact {
        sample: 1,
        evidence: [3; 32],
        mapping: Some([2; 32]),
        lower_ns: 0,
        upper_ns: 0,
        arrived_ns: 0,
        until_ns: if key.as_str() == "pose" {
            41_666_667
        } else {
            80_000_000
        },
        state: Grade::Pass,
    })
}

fn written(at_ns: u64) -> Option<Actual> {
    Some(Actual {
        intent: [1; 32],
        written: true,
        at_ns: Some(at_ns),
        intact: Grade::Pass,
    })
}

/// Exercise a Use 2 guard on the same allocator-free targets as Use 1.
#[inline(never)]
fn guarded_boundary() {
    let guards = [Guard {
        name: Id::new("authority").unwrap(),
        intent: window().intent,
        seal: [8; 32],
        since_ns: 0,
        mode: GuardMode::Interlock,
    }];
    let mut c = check(40_000_000);
    c.bound_ns = Some(1);
    for (end, expected) in [(40_000_001, Grade::Unknown), (40_000_002, Grade::Pass)] {
        let mut slots = rules();
        let mut trial = GuardedAttempt::new(window(), &mut slots, &guards).unwrap();
        let decision = trial.first(
            c,
            |_| {
                Some(GuardEvidence {
                    basis: GuardBasis::Monitor,
                    coverage: Coverage {
                        seal: [8; 32],
                        from_ns: 0,
                        through_ns: c.at_ns,
                        intact: Grade::Pass,
                    },
                    protected_until_ns: Some(end),
                })
            },
            frame,
        );
        assert_eq!(decision.verdict, expected);
        assert_eq!(trial.record(None).state, "unknown");
    }
}

/// Shared with the standalone embedded link test.
#[inline(never)]
pub fn boundary() -> i32 {
    let mut slots = rules();
    let mut installed = Requirements::prepare(&mut slots).unwrap();
    let mut attempt = installed.start(window()).unwrap();
    let mut evidence = check(41_666_666);
    evidence.bound_ns = Some(1);
    assert_eq!(attempt.first(evidence, frame).reason, "stale");
    assert_eq!(attempt.record(None).state, "unknown");
    let mut fresh = installed
        .start(Window {
            intent: [4; 32],
            ..window()
        })
        .unwrap();
    let next = |t| Check {
        current: Some([4; 32]),
        ..check(t)
    };
    assert_eq!(fresh.first(next(41_666_666), frame).verdict, Grade::Pass);
    let actual = Actual {
        intent: [4; 32],
        ..written(41_666_666).unwrap()
    };
    assert_eq!(fresh.record(Some(actual)).reason, "confirmed");
    assert_eq!(fresh.watch(next(48_000_000), frame).verdict, Grade::Pass);
    let untrusted = fresh.watch(next(50_000_000), |_| None);
    assert_eq!(untrusted.verdict, Grade::Unknown);
    assert_eq!(fresh.watch(next(50_000_001), frame).reason, "inactive");
    guarded_boundary();
    41_666_667
}

#[test]
fn use_boundary() {
    assert_eq!(boundary(), 41_666_667);
}

#[test]
fn never_consumes_the_same_candidate_twice() {
    let mut r = rules();
    let mut a = Attempt::new(window(), &mut r).unwrap();
    assert_eq!(a.first(check(41_666_666), frame).verdict, Grade::Pass);
    assert_eq!(a.first(check(41_666_666), frame).reason, "inactive");
    assert_eq!(
        a.record(written(41_666_666)),
        Report {
            state: "written",
            reason: "denied"
        }
    );
    assert_eq!(a.watch(check(42_000_000), frame).reason, "inactive");
}

#[test]
fn stale_entry_does_not_fail_after_a_confirmed_start_but_loss_of_monitoring_latches() {
    let mut r = rules();
    let mut a = Attempt::new(window(), &mut r).unwrap();
    assert_eq!(a.first(check(41_666_666), frame).next_ns, Some(51_666_666));
    assert_eq!(a.record(written(41_666_666)).reason, "confirmed");
    let decision = a.watch(check(48_000_000), |id| {
        assert_eq!(id.as_str(), "space");
        frame(id)
    });
    assert_eq!(decision.next_ns, Some(58_000_000));
    assert_eq!(a.watch(check(58_000_000), frame).reason, "gap");
    assert_eq!(a.watch(check(58_000_001), frame).reason, "inactive");
}

#[test]
fn missing_evidence_does_not_authorize_another_attempt() {
    let mut r = rules();
    let mut a = Attempt::new(window(), &mut r).unwrap();
    let result = a.first(check(40_000_000), |_| None);
    assert!(result.open);
    assert_eq!(result.verdict, Grade::Unknown);
    assert_eq!(a.record(None).state, "unknown");
    assert_eq!(a.first(check(40_000_001), frame).reason, "inactive");
}

#[test]
fn bad_windows_and_duplicate_names_do_not_create_an_attempt() {
    let mut r = rules();
    assert!(
        Attempt::new(
            Window {
                watch_ns: weftlark::MAX_TIME + 1,
                ..window()
            },
            &mut r
        )
        .is_none()
    );
    assert!(Attempt::new(window(), &mut r[0..1]).is_none());
    r[1] = Requirement::new(Id::new("pose").unwrap(), true, [2; 32], 1);
    assert!(Attempt::new(window(), &mut r).is_none());
}

#[test]
fn apparently_identical_endpoints_cannot_mask_an_interruption() {
    let span = |a, b| Coverage {
        seal: [5; 32],
        from_ns: a,
        through_ns: b,
        intact: Grade::Pass,
    };
    assert!(Continuity::new([5; 32], weftlark::MAX_TIME + 1).is_none());
    for (proof, expected) in [
        (None, Grade::Unknown),
        (Some(span(12, 12)), Grade::Unknown), // second point, no coverage
        (Some(span(10, 11)), Grade::Unknown),
        (Some(span(10, 13)), Grade::Unknown),
        (Some(span(8, 12)), Grade::Unknown), // predates this installation
        (
            Some(Coverage {
                intact: Grade::Unknown,
                ..span(10, 12)
            }),
            Grade::Unknown,
        ),
        (
            Some(Coverage {
                intact: Grade::Fail,
                ..span(10, 12)
            }),
            Grade::Fail,
        ),
        (
            Some(Coverage {
                seal: [6; 32],
                ..span(10, 12)
            }),
            Grade::Fail,
        ),
    ] {
        let mut live = Continuity::new([5; 32], 9).unwrap();
        assert_eq!(live.check(10, Some(span(9, 10))), Grade::Pass);
        assert_eq!(live.check(12, proof), expected);
        let mut c = check(13);
        c.authority = live.check(13, Some(span(9, 13)));
        assert_eq!(c.authority, expected);
        let mut requirements = rules();
        let mut attempt = Attempt::new(window(), &mut requirements).unwrap();
        assert_eq!(attempt.first(c, frame).verdict, expected);
    }
    let mut intact = Continuity::new([5; 32], 9).unwrap();
    assert_eq!(intact.check(10, Some(span(9, 10))), Grade::Pass);
    assert_eq!(intact.check(11, Some(span(10, 11))), Grade::Pass);
    assert_eq!(intact.check(12, Some(span(9, 12))), Grade::Pass);
    assert_eq!(intact.check(11, Some(span(9, 11))), Grade::Unknown);
}
