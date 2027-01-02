use weftlark::{Grade, Id, MAX_TIME};
use weftlark_supervision::evidence_window::*;

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}

fn binding() -> Binding {
    Binding {
        plan: id("berth"),
        run: id("attempt.1"),
        source: id("ruler.1"),
        calibration: id("zero.1"),
        clock: id("clock.1"),
    }
}

fn slot(at: u64) -> Slot {
    Slot {
        from_ns: at,
        through_ns: at,
        phase: id("after"),
    }
}

fn plan(slots: &[Slot]) -> Window<'_> {
    Window {
        binding: binding(),
        slots,
        deadline_ns: 9,
    }
}

fn sample(binding: &Binding, seq: u64, at: u64) -> Report<'_, i32> {
    Report::Sample {
        binding,
        seq,
        phase: id("after"),
        low_ns: at,
        high_ns: at,
        ready_ns: at,
        value: 0,
    }
}

#[test]
fn every_identity_is_checked_at_use_and_at_capture() {
    let key = binding();
    let slots = [slot(3), slot(4)];
    let window = plan(&slots);
    for changed in [
        Binding {
            plan: id("elsewhere"),
            ..key
        },
        Binding {
            run: id("attempt.2"),
            ..key
        },
        Binding {
            source: id("ruler.2"),
            ..key
        },
        Binding {
            calibration: id("zero.2"),
            ..key
        },
        Binding {
            clock: id("clock.2"),
            ..key
        },
    ] {
        let reports = [sample(&key, 1, 3), sample(&changed, 2, 4)];
        assert_eq!(
            window.review(Some(changed), 9, &reports).unwrap_err(),
            Error::Obsolete
        );
        assert_eq!(
            window.review(Some(key), 9, &reports).unwrap_err(),
            Error::Binding
        );
    }
}

#[test]
fn gaps_preserve_origin_order_zero_and_cost() {
    let k = binding();
    let slots = [slot(1), slot(2), slot(3), slot(4)];
    let mut reports = [
        Report::Skip,
        sample(&k, 2, 2),
        Report::Miss,
        sample(&k, 5, 4),
    ];
    let checked = plan(&slots).review(Some(k), 4, &reports).unwrap();
    assert_eq!(checked.attempts, 3);
    assert_eq!(checked.valid, 2);
    assert!(checked.values().eq([None, Some(&0), None, Some(&0)]));
    reports[3] = sample(&k, 2, 4);
    assert_eq!(
        plan(&slots).review(Some(k), 4, &reports).unwrap_err(),
        Error::Order
    );
}

#[test]
fn invalid_plans_and_truncated_history_never_return_a_prefix() {
    let key = binding();
    let input = [Report::<()>::Skip; 2];
    let check = |w: Window<'_>| {
        assert_eq!(w.review(Some(key), 9, &input).unwrap_err(), Error::Invalid);
    };
    check(plan(&[]));
    check(plan(&[slot(1)]));
    check(plan(&[slot(1), slot(2), slot(3)]));
    check(plan(&[slot(1), slot(1)]));
    check(plan(&[slot(1), slot(10)]));
    check(plan(&[
        slot(1),
        Slot {
            through_ns: 2,
            ..slot(3)
        },
    ]));
    check(plan(&[
        slot(1),
        Slot {
            phase: Id::default(),
            ..slot(3)
        },
    ]));
    check(Window {
        deadline_ns: MAX_TIME + 1,
        ..plan(&[slot(1), slot(3)])
    });
}

#[test]
fn finding_is_unanimous_nonempty_and_permutation_invariant() {
    let mut votes = Consensus::default();
    assert_eq!(votes.result(), Err(Conflict));
    for first in [Grade::Pass, Grade::Fail, Grade::Unknown] {
        for other in [Grade::Pass, Grade::Fail, Grade::Unknown] {
            votes = Consensus::default();
            votes.include(first);
            assert_eq!(votes.result(), Ok(first));
            votes.include(other);
            votes.include(first);
            assert_eq!(
                votes.result(),
                Ok(if first == other {
                    first
                } else {
                    Grade::Unknown
                })
            );
        }
    }
}
