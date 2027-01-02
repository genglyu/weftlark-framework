use weftlark::*;
use weftlark_supervision::*;

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}

fn key() -> Key {
    Key {
        resource: id("axis"),
        task: id("move"),
        generation: 3,
    }
}

fn obs(sample: u32, time: u64) -> Observe {
    Observe {
        stamp: Stamp {
            clock: id("sim"),
            context: id("bench"),
            sampled_ns: time,
            error_ns: 0,
        },
        sample,
        clear: true,
        values: Values::from_slice(&[0]).unwrap(),
    }
}

fn write(seq: u32, end: u64) -> Write {
    Write {
        key: key(),
        seq,
        starts_ns: end - 10,
        ends_ns: end,
        values: Values::from_slice(&[1]).unwrap(),
    }
}

fn watch(limit: u32) -> Watch {
    Watch::new(
        key(),
        &obs(1, 0),
        10,
        Limits {
            improvement: 2,
            max_misses: 2,
            max_writes: limit,
        },
        0,
        30,
    )
    .unwrap()
}

#[test]
fn settle_each_commit_with_one_fresh_post_pulse_sample() {
    let mut w = watch(1);
    let pulse = write(4, 90);
    w.committed(&pulse).unwrap();
    assert_eq!(w.committed(&pulse), Err(WatchError::UnexpectedWrite));
    let mut o = obs(2, 90);
    let other = Key {
        generation: 4,
        ..key()
    };
    assert_eq!(w.observe(other, &o, 0, 90), Err(WatchError::WrongRun));
    for now in [89, 120, 121, u64::MAX] {
        let mut branch = watch(1);
        branch.committed(&pulse).unwrap();
        assert_eq!(
            branch.observe(key(), &o, 0, now),
            Err(WatchError::UnusableSample)
        );
    }
    o.clear = false;
    assert!(w.observe(key(), &o, 0, 91).is_err());
    o.clear = true;
    o.stamp.error_ns = 1;
    assert!(w.observe(key(), &o, 0, 91).is_err()); // lower bound 89
    o.stamp.sampled_ns = 91;
    assert!(w.observe(key(), &o, 0, 91).is_err()); // upper bound 92
    let mut expired = watch(1);
    expired.committed(&pulse).unwrap();
    assert!(expired.observe(key(), &o, 0, 120).is_err()); // expires at lower + 30
    assert_eq!(expired.state(), Progress::AwaitingFeedback);
    assert_eq!(
        expired.observe(key(), &obs(3, 121), 0, 121),
        Ok(Progress::BudgetSpent)
    );
    assert_eq!(w.state(), Progress::AwaitingFeedback);
    assert_eq!(w.observe(key(), &o, 0, 119), Ok(Progress::BudgetSpent));
    assert_eq!(
        w.observe(key(), &o, 0, 119),
        Err(WatchError::UnexpectedSample)
    );
    assert!(w.committed(&write(5, 130)).is_err());
}

#[test]
fn small_improvements_accumulate_but_oscillation_cannot_reset_the_watch() {
    let mut w = watch(8);
    for (i, remaining) in [9, 8, 9, 8].into_iter().enumerate() {
        let seq = i as u32 + 1;
        let t = u64::from(seq) * 10;
        w.committed(&write(seq, t)).unwrap();
        assert!(w.observe(key(), &obs(seq, t), 0, t).is_err());
        let state = w.observe(key(), &obs(seq + 1, t), remaining, t).unwrap();
        assert_eq!(
            state,
            if i == 3 {
                Progress::Stalled
            } else {
                Progress::Ready
            }
        );
    }
    assert!(w.committed(&write(5, 50)).is_err());
}

fn source(sensor: &str, zero: &str) -> Sources<'static> {
    Sources {
        sensor: id(sensor),
        calibration: id(zero),
        other_roots: Some(&[]),
    }
}

fn claim() -> Claim {
    Claim {
        run: id("sim.1"),
        key: key(),
        goal: id("station"),
        criterion: id("near"),
        subject: id("table"),
        quantity: id("position"),
        unit: id("mm"),
        stamp: obs(1, 120).stamp,
        proof: 1,
    }
}

#[test]
fn shared_roots_and_incomplete_inventory_never_reach_the_grader() {
    let c = claim();
    let control = source("encoder", "zero");
    let station = source("scale", "bench");
    let roots = [control.calibration];
    let mut r = Reading {
        claim: c,
        capture: id("raw.1"),
        sources: station,
        value: 42,
    };
    assert_eq!(
        c.grade(control, &r, |x| if *x == 47 {
            Grade::Pass
        } else {
            Grade::Fail
        }),
        Ok(Grade::Fail)
    );
    for s in [
        control,
        source("scale", "zero"),
        Sources {
            other_roots: Some(&roots),
            ..station
        },
    ] {
        r.sources = s;
        assert!(matches!(
            c.grade(control, &r, |_| panic!()),
            Err(Gap::Shared(_))
        ));
    }
    r.sources.other_roots = None;
    assert_eq!(c.grade(control, &r, |_| panic!()), Err(Gap::Incomplete));
    r.sources = station;
    r.capture = Id::default();
    assert_eq!(c.grade(control, &r, |_| panic!()), Err(Gap::Incomplete));
}

#[test]
fn the_measurement_must_answer_this_question() {
    let c = claim();
    for other in [
        Claim {
            run: id("sim.2"),
            ..c
        },
        Claim {
            key: Key {
                generation: 2,
                ..key()
            },
            ..c
        },
        Claim {
            goal: id("other"),
            ..c
        },
        Claim {
            criterion: id("loose"),
            ..c
        },
        Claim {
            subject: id("other"),
            ..c
        },
        Claim {
            quantity: id("speed"),
            ..c
        },
        Claim {
            unit: id("cm"),
            ..c
        },
        Claim { proof: 2, ..c },
        Claim {
            stamp: obs(1, 119).stamp,
            ..c
        },
    ] {
        let r = Reading {
            claim: other,
            capture: id("raw"),
            sources: source("scale", "bench"),
            value: 47,
        };
        assert_eq!(
            c.grade(source("encoder", "zero"), &r, |_| panic!()),
            Err(Gap::WrongClaim)
        );
    }
}

fn item(subject: Id, grade: Grade) -> Reading<'static, Finding> {
    Reading {
        claim: claim(),
        capture: id("station.frame"),
        sources: source("scale", "bench"),
        value: Finding {
            subject,
            grade,
            until_ns: 200,
        },
    }
}

#[test]
fn neither_duplication_nor_filtering_can_complete_a_named_roster() {
    let (a, b) = (id("a"), id("b"));
    for invalid in [&[][..], &[a, a], &[b, a], &[Id::default()]] {
        assert_eq!(
            Completion::new(claim(), TargetScope::Named, invalid, 30).unwrap_err(),
            CompletionError::InvalidRoster
        );
    }
    let roster = [a, b];
    let order = Completion::new(claim(), TargetScope::Named, &roster, 30).unwrap();
    let check = |records: &[Reading<'_, Finding>]| {
        order.review(121, source("encoder", "zero"), records, None)
    };
    for subjects in [[a, a], [b, a], [a, id("c")]] {
        assert_eq!(
            check(&subjects.map(|s| item(s, Grade::Pass))),
            Err(CompletionError::InvalidFindings)
        );
    }
    assert_eq!(
        check(&[item(b, Grade::Pass)]).unwrap().target,
        Grade::Unknown
    );
    assert_eq!(check(&[item(b, Grade::Fail)]).unwrap().target, Grade::Fail);
}

#[test]
fn roster_proof_and_rows_must_belong_to_one_live_snapshot() {
    let roster = [id("a"), id("b")];
    let mut c = claim();
    c.stamp.error_ns = 2;
    let order =
        Completion::new(c, TargetScope::Survey { allow_empty: false }, &roster, 30).unwrap();
    let rows = roster.map(|s| Reading {
        claim: c,
        ..item(s, Grade::Pass)
    });
    let mut survey = Reading {
        claim: c,
        capture: id("survey"),
        sources: source("scanner", "bench"),
        value: Inventory {
            subjects: &roster,
            until_ns: 150,
        },
    };
    let control = source("encoder", "zero");
    // 120 ± 2, so the first possible review is 122 and expiry is 148.
    for (t, grade) in [
        (121, Grade::Unknown),
        (122, Grade::Pass),
        (147, Grade::Pass),
        (148, Grade::Unknown),
    ] {
        assert_eq!(
            order
                .review(t, control, &rows, Some(&survey))
                .unwrap()
                .target,
            grade
        );
    }
    survey.claim.proof += 1;
    let gap = order.review(122, control, &rows, Some(&survey)).unwrap();
    assert_eq!(
        (gap.target, gap.basis, gap.passed),
        (Grade::Unknown, Basis::Unproved, 2)
    );
    survey.claim = c;
    survey.value.subjects = &roster[..1];
    assert_eq!(
        order
            .review(122, control, &rows, Some(&survey))
            .unwrap()
            .basis,
        Basis::Unproved
    );
    assert_eq!(
        order
            .review(
                122,
                control,
                &[Reading {
                    claim: c,
                    ..item(roster[0], Grade::Fail)
                }],
                None
            )
            .unwrap()
            .target,
        Grade::Fail
    );
}
