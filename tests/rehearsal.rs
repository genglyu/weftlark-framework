//! Offline method review with fixed inputs. No simulator or device is required.
#![no_std]

use weftlark::rehearsal::{
    Coverage, Event, Method, Prediction, Question, Reason, Review, Skip, Step, Ticket,
};
use weftlark::{Grade, MAX_TIME, residual::Band};

const Q: Question = Question {
    job: [1; 32],
    domain: [2; 32],
    accept: band(-1, 1),
    issued_ns: 10,
    until_ns: 40,
    reserve_ns: 5,
};
const INSIDE: Step = Step::Done {
    grade: Grade::Pass,
    reason: Reason::Inside,
};
const OUTSIDE: Step = Step::Done {
    grade: Grade::Fail,
    reason: Reason::Outside,
};

const fn unknown(reason: Reason) -> Step {
    Step::Done {
        grade: Grade::Unknown,
        reason,
    }
}

const fn band(low: i32, high: i32) -> Band {
    Band { low, high }
}

const fn method(id: u8, radius: u32, cost_ns: u64) -> Method {
    Method {
        id: [id; 32],
        coverage: Some(Coverage {
            domain: Q.domain,
            radius,
            cost_ns,
        }),
    }
}

fn ticket(id: u8, started_ns: u64) -> Ticket {
    Ticket {
        job: Q.job,
        method: [id; 32],
        started_ns,
    }
}

fn reply(t: Ticket, band: Band) -> Event {
    Event::Reply(
        t,
        Some(Prediction {
            band,
            trace: [t.method[0] ^ 0x80; 32],
        }),
    )
}

fn start(r: &mut Review<'_>, id: u8, now: u64) -> Ticket {
    let t = ticket(id, now);
    assert_eq!(r.advance(now, Some(Q.job), Event::Poll), Step::Try(t));
    t
}

fn single(accept: Band, prediction: Band, radius: u32) -> Step {
    let methods = [method(3, radius, 4)];
    let mut r = Review::new(Question { accept, ..Q }, &methods).unwrap();
    let t = start(&mut r, 3, 10);
    r.advance(14, Some(Q.job), reply(t, prediction))
}

#[test]
fn installation_validates_even_unused_methods() {
    let known = method(3, 0, 4);
    let absent = Method {
        coverage: None,
        ..known
    };
    let bad = [known, absent];
    let no_time = [absent, method(4, 0, 0)];
    let impossible = [method(3, 0, MAX_TIME + 1)];
    for methods in [&[][..], &bad, &no_time, &impossible] {
        assert!(matches!(Review::new(Q, methods), Err(Reason::Invalid)));
    }
    for question in [
        Question {
            accept: band(1, 0),
            ..Q
        },
        Question {
            issued_ns: Q.until_ns,
            ..Q
        },
        Question {
            issued_ns: Q.until_ns + 1,
            ..Q
        },
        Question {
            until_ns: MAX_TIME + 1,
            ..Q
        },
        Question {
            reserve_ns: u64::MAX,
            ..Q
        },
    ] {
        assert!(matches!(
            Review::new(question, &[known]),
            Err(Reason::Invalid)
        ));
    }
}

#[test]
fn only_covered_methods_in_this_domain_can_consume_budget() {
    let missing = Method {
        id: [3; 32],
        coverage: None,
    };
    let foreign = Method {
        id: [4; 32],
        coverage: Some(Coverage {
            domain: [20; 32],
            radius: 0,
            cost_ns: 1,
        }),
    };
    let excluded = [missing, foreign];
    let mut r = Review::new(Q, &excluded).unwrap();
    assert_eq!(
        r.advance(10, Some(Q.job), Event::Poll),
        unknown(Reason::Unresolved)
    );
    let methods = [
        missing,
        foreign,
        method(5, 0, 5),
        method(6, 0, 3),
        method(7, 0, 1),
    ];
    let mut r = Review::new(Q, &methods).unwrap();
    // 30 + 5 + reserve equals the deadline. Prefer the first fitting method.
    let mut skips = [
        (missing.id, Skip::Unverified),
        (foreign.id, Skip::DifferentDomain),
        (methods[2].id, Skip::InsufficientTime),
    ]
    .into_iter();
    let a = ticket(6, 30);
    let b = ticket(7, 33);
    for (now, event, expected) in [
        (30, Event::Poll, Step::Try(a)),
        (32, Event::Poll, Step::Waiting),
        (33, Event::Reply(a, None), Step::Try(b)),
        (34, reply(b, band(0, 0)), INSIDE),
        (34, Event::Poll, Step::Closed),
    ] {
        let step = r.advance_with(now, Some(Q.job), event, |id, why| {
            assert_eq!(skips.next(), Some((id, why)));
        });
        assert_eq!(step, expected);
        assert_eq!(skips.len(), 0);
    }

    #[cfg(panic = "unwind")]
    {
        extern crate std;
        use std::panic::{AssertUnwindSafe, catch_unwind};

        let mut r = Review::new(Q, &methods).unwrap();
        let trap = catch_unwind(AssertUnwindSafe(|| {
            r.advance_with(30, Some(Q.job), Event::Poll, |_, why| {
                if why == Skip::DifferentDomain {
                    panic!("audit interrupted after the first skip");
                }
            })
        }));
        assert!(trap.is_err());
        assert_eq!(r.advance(31, Some(Q.job), Event::Poll), Step::Closed);
    }
}

#[test]
fn admission_and_retry_each_reserve_downstream_time() {
    let methods = [method(3, 1, 4), method(4, 0, 1)];
    let mut r = Review::new(Q, &methods).unwrap();
    let t = start(&mut r, 3, 30);
    assert_eq!(r.advance(34, Some(Q.job), Event::Poll), Step::Waiting);
    // The first reply is on time but ambiguous. The next would finish too late.
    assert_eq!(
        r.advance(34, Some(Q.job), reply(t, band(1, 1))),
        unknown(Reason::Budget)
    );
    let mut r = Review::new(Q, &methods).unwrap();
    assert_eq!(
        r.advance(34, Some(Q.job), Event::Poll),
        unknown(Reason::Budget)
    );
    let mut r = Review::new(Q, &methods).unwrap();
    let t = start(&mut r, 3, 30);
    assert_eq!(
        r.advance(35, Some(Q.job), reply(t, band(0, 0))),
        unknown(Reason::Budget)
    );
}

#[test]
fn expiration_revocation_and_lost_time_are_terminal() {
    let methods = [method(3, 0, 4), method(4, 0, 1)];
    let t = ticket(3, 12);
    for (now, current, event, reason) in [
        (13, None, reply(t, band(0, 0)), Reason::Obsolete),
        (11, None, Event::Poll, Reason::Obsolete),
        (12, Some([99; 32]), reply(t, band(0, 0)), Reason::Obsolete),
        (11, Some(Q.job), Event::Poll, Reason::Clock),
        (MAX_TIME + 1, Some(Q.job), Event::Poll, Reason::Clock),
        (17, Some(Q.job), Event::Poll, Reason::Overrun),
        (17, Some(Q.job), reply(t, band(0, 0)), Reason::Overrun),
        (
            17,
            Some(Q.job),
            Event::Reply(ticket(4, 12), None),
            Reason::Overrun,
        ),
        (40, Some(Q.job), Event::Poll, Reason::Budget),
    ] {
        let mut r = Review::new(Q, &methods).unwrap();
        start(&mut r, 3, 12);
        assert_eq!(r.advance(now, current, event), unknown(reason));
        assert_eq!(
            r.advance(17, Some(Q.job), reply(t, band(0, 0))),
            Step::Closed
        );
    }
    // Still after dispatch, but earlier than a poll already delivered.
    let mut r = Review::new(Q, &methods).unwrap();
    start(&mut r, 3, 12);
    assert_eq!(r.advance(15, Some(Q.job), Event::Poll), Step::Waiting);
    assert_eq!(
        r.advance(14, Some(Q.job), reply(t, band(0, 0))),
        unknown(Reason::Clock)
    );
}

#[test]
fn every_reply_is_bound_to_the_current_job_method_and_start() {
    let methods = [method(3, 0, 4), method(4, 0, 1)];
    let a = ticket(3, 10);
    for wrong in [Ticket { job: [8; 32], ..a }, ticket(4, 10), ticket(3, 11)] {
        for prediction in [band(0, 0), band(2, 1)] {
            let mut r = Review::new(Q, &methods).unwrap();
            start(&mut r, 3, 10);
            assert_eq!(
                r.advance(11, Some(Q.job), reply(wrong, prediction)),
                unknown(Reason::Mismatch)
            );
        }
    }
    let mut r = Review::new(Q, &methods).unwrap();
    assert_eq!(
        r.advance(10, Some(Q.job), reply(a, band(0, 0))),
        unknown(Reason::Mismatch)
    );
    let mut r = Review::new(Q, &methods).unwrap();
    start(&mut r, 3, 10);
    assert_eq!(
        r.advance(10, Some(Q.job), Event::Reply(a, None)),
        Step::Try(ticket(4, 10))
    );
    assert_eq!(
        r.advance(10, Some(Q.job), reply(a, band(0, 0))),
        unknown(Reason::Mismatch)
    );
    assert_eq!(single(Q.accept, band(2, 1), 0), unknown(Reason::Invalid));
}

#[test]
fn no_prediction_or_a_previous_failed_poll_is_not_evidence() {
    let methods = [method(3, 0, 1)];
    let mut r = Review::new(Q, &methods).unwrap();
    let t = start(&mut r, 3, 10);
    assert_eq!(
        r.advance(11, Some(Q.job), Event::Reply(t, None)),
        unknown(Reason::Unresolved)
    );
    assert_eq!(
        r.advance(11, Some(Q.job), reply(t, band(0, 0))),
        Step::Closed
    );
    let mut r = Review::new(Q, &methods).unwrap();
    assert_eq!(
        r.advance(9, Some(Q.job), Event::Poll),
        unknown(Reason::Clock)
    );
}

#[test]
fn disagreement_survives_missing_results_and_a_locally_decisive_reply() {
    let methods = [
        method(3, 0, 1),
        method(4, 0, 1),
        method(5, 0, 1),
        method(6, 0, 1),
    ];
    let mut r = Review::new(Q, &methods).unwrap();
    let a = start(&mut r, 3, 10);
    let b = ticket(4, 11);
    let c = ticket(5, 12);
    let d = ticket(6, 13);
    assert_eq!(
        r.advance(11, Some(Q.job), reply(a, band(-3, 0))),
        Step::Try(b)
    );
    // The intersection {0} would pass. Neither individual interval suffices.
    assert_eq!(
        r.advance(12, Some(Q.job), reply(b, band(0, 3))),
        Step::Try(c)
    );
    assert_eq!(
        r.advance(13, Some(Q.job), Event::Reply(c, None)),
        Step::Try(d)
    );
    // This point agrees with the second method only. Checking just the last
    // available prediction would lose the first method's contradiction.
    assert_eq!(
        r.advance(14, Some(Q.job), reply(d, band(1, 1))),
        unknown(Reason::Conflict)
    );
}

#[test]
fn an_understated_radius_can_produce_a_false_positive() {
    // A one-unit modelling error can cross the accepted upper endpoint.
    let predicted = band(1, 1);
    let actual = 2;
    assert!(actual > Q.accept.high);
    assert_eq!(single(Q.accept, predicted, 0), INSIDE);
    assert_eq!(single(Q.accept, predicted, 1), unknown(Reason::Unresolved));
    assert_eq!(single(Q.accept, band(0, 0), 1), INSIDE);
    assert_eq!(single(Q.accept, band(2, 2), 1), unknown(Reason::Unresolved));
    assert_eq!(single(Q.accept, band(3, 3), 1), OUTSIDE);
}

#[test]
fn wide_error_bounds_do_not_clip_at_signed_endpoints() {
    let (lo, hi) = (i32::MIN, i32::MAX);
    for (x, y) in [(lo, hi), (hi, lo)] {
        assert_eq!(
            single(band(lo, hi), band(x, x), 1),
            unknown(Reason::Unresolved)
        );
        assert_eq!(
            single(band(y, y), band(x, x), u32::MAX),
            unknown(Reason::Unresolved)
        );
        assert_eq!(single(band(y, y), band(x, x), u32::MAX - 1), OUTSIDE);
    }
}

#[test]
fn huge_cost_or_reserve_cannot_create_a_window() {
    let q = Question {
        issued_ns: MAX_TIME - 3,
        until_ns: MAX_TIME,
        reserve_ns: 1,
        ..Q
    };
    let methods = [method(3, 0, MAX_TIME), method(4, 0, 1)];
    let mut r = Review::new(q, &methods).unwrap();
    let t = start(&mut r, 4, MAX_TIME - 3);
    assert_eq!(
        r.advance(MAX_TIME - 2, Some(Q.job), reply(t, band(0, 0))),
        INSIDE
    );
    let mut r = Review::new(
        Question {
            reserve_ns: MAX_TIME,
            ..q
        },
        &methods,
    )
    .unwrap();
    assert_eq!(
        r.advance(MAX_TIME - 3, Some(Q.job), Event::Poll),
        unknown(Reason::Budget)
    );
}

fn intervals(extent: i32) -> impl Iterator<Item = Band> {
    (-extent..=extent).flat_map(move |lo| (lo..=extent).map(move |hi| band(lo, hi)))
}

// Independently enumerate each possible integer result, with one bit per
// point in [-4,4]. This oracle never computes widened interval endpoints.
fn points(b: Band, radius: u32) -> u16 {
    let r = i32::try_from(radius).unwrap();
    let mut mask = 0;
    for predicted in b.low..=b.high {
        for error in -r..=r {
            mask |= 1 << (predicted + error + 4);
        }
    }
    mask
}

fn grade(mask: u16, accepted: u16) -> Step {
    if mask & !accepted == 0 {
        INSIDE
    } else if mask & accepted == 0 {
        OUTSIDE
    } else {
        unknown(Reason::Unresolved)
    }
}

#[test]
fn exhaustive_small_bounds_and_followups_match_reachable_point_sets() {
    let models = || intervals(2).flat_map(|b| (0..=2).map(move |r| (b, r, points(b, r))));
    let (mut singles, mut pairs, mut conflicts, mut shortcuts) = (0, 0, 0, 0);
    let undecided = unknown(Reason::Unresolved);
    for accept in intervals(4) {
        let goal = points(accept, 0);
        for (a, ra, left) in models() {
            let expected = grade(left, goal);
            assert_eq!(single(accept, a, ra), expected, "{accept:?} {a:?} +/- {ra}");
            singles += 1;
            if expected != undecided {
                continue;
            }
            for (b, rb, right) in models() {
                let methods = [method(3, ra, 1), method(4, rb, 1)];
                let mut r = Review::new(Question { accept, ..Q }, &methods).unwrap();
                let ta = start(&mut r, 3, 10);
                let tb = ticket(4, 11);
                assert_eq!(r.advance(11, Some(Q.job), reply(ta, a)), Step::Try(tb));
                let common = left & right;
                let next = if common == 0 {
                    conflicts += 1;
                    unknown(Reason::Conflict)
                } else {
                    let independent = grade(right, goal);
                    if independent == undecided && grade(common, goal) != undecided {
                        shortcuts += 1;
                    }
                    independent
                };
                assert_eq!(
                    r.advance(12, Some(Q.job), reply(tb, b)),
                    next,
                    "{accept:?} {a:?} +/- {ra}, {b:?} +/- {rb}"
                );
                pairs += 1;
            }
        }
    }
    assert_eq!(
        (singles, pairs, conflicts, shortcuts),
        (2025, 48600, 1668, 1824)
    );
}
