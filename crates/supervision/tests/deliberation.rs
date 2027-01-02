use weftlark::{Grade, Grade::*, Id, MAX_TIME};
use weftlark_supervision::deliberation::{
    Decision::{Ask, Offer, Required, Wait},
    Event::*,
    Signal::*,
    Stop::*,
    *,
};

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}

fn key() -> Key {
    Key {
        question: id("push-3"),
        snapshot: id("contact-9"),
        epoch: id("grant-2"),
        clock: id("clock-5"),
        roster: id("methods-4"),
    }
}

fn substitutions(value: Id) -> [Key; 5] {
    let mut keys = [key(); 5];
    keys[0].question = value;
    keys[1].snapshot = value;
    keys[2].epoch = value;
    keys[3].clock = value;
    keys[4].roster = value;
    keys
}

fn method(name: &str, slice_ns: u64) -> Method {
    Method {
        id: id(name),
        slice_ns: Some(slice_ns),
    }
}

fn ticket_for(name: &str, opened_ns: u64, until_ns: u64) -> Ticket {
    Ticket {
        key: key(),
        method: id(name),
        opened_ns,
        until_ns,
    }
}

fn plan(methods: &[Method]) -> Plan<'_> {
    Plan {
        key: key(),
        incumbent: id("push"),
        evidence: Evidence {
            record: id("crate-stalled"),
            tracking: Pass,
            progress: Fail,
        },
        methods,
    }
}

fn candidate() -> Candidate {
    Candidate {
        program: id("reposition"),
        record: id("review"),
        feasible: Pass,
    }
}

fn window([reply_before_ns, e, re, c, rc, f, rf]: [u64; 7]) -> Window {
    let path = |before_ns, reserve_ns| Reserve {
        before_ns,
        reserve_ns,
    };
    Window {
        reply_before_ns,
        effect: path(e, re),
        completion: path(c, rc),
        fallback: path(f, rf),
    }
}

fn at(now_ns: u64) -> Check {
    Check {
        current: Some(key()),
        now_ns,
        required: false,
        window: Some(window([100, 80, 20, 200, 130, 95, 25])),
    }
}

fn pending(methods: &[Method]) -> (Round<'_>, Ticket) {
    let (round, decision) = plan(methods).open(at(10), None);
    let Ask(ticket) = decision else {
        panic!("{decision:?}")
    };
    (round, ticket)
}

fn assert_closed(mut round: Round<'_>) {
    assert_eq!(round.wait_before_ns(), None);
    assert_eq!(round.advance(at(11), Poll), Decision::Stop(Closed));
}

#[test]
fn tracking_and_task_progress_both_gate_the_incumbent() {
    let mut p = plan(&[]);
    let original = Candidate {
        program: p.incumbent,
        ..candidate()
    };
    for (tracking, progress, signal) in [
        (Pass, Pass, Nominal),
        (Pass, Fail, Deviation),
        (Pass, Unknown, Uncertain),
        (Fail, Pass, Deviation),
        (Fail, Fail, Deviation),
        (Fail, Unknown, Deviation),
        (Unknown, Pass, Uncertain),
        (Unknown, Fail, Deviation),
        (Unknown, Unknown, Uncertain),
    ] {
        p.evidence = Evidence {
            tracking,
            progress,
            record: id("dual-assessment"),
        };
        assert_eq!(p.evidence.signal(), signal);
        let expected = if signal == Nominal {
            Offer(p.incumbent)
        } else {
            Decision::Stop(Exhausted)
        };
        assert_eq!(p.open(at(10), Some(original)).1, expected);
        let (round, decision) = p.open(at(10), Some(candidate()));
        assert_eq!(decision, Offer(candidate().program));
        assert_closed(round);
        for c in [original, candidate()] {
            for feasible in [Fail, Unknown] {
                let local = Candidate { feasible, ..c };
                assert_eq!(p.open(at(10), Some(local)).1, Decision::Stop(Exhausted));
            }
        }
    }
}

#[test]
fn each_path_reserves_from_handback_and_rejects_its_endpoint() {
    let methods = [
        method("too-long", 51),
        method("full", 50),
        method("short", 5),
    ];
    for limits in [
        [60, 80, 10, 200, 130, 95, 25],
        [100, 80, 20, 200, 130, 95, 25],
        [100, 80, 10, 200, 140, 95, 25],
        [100, 80, 10, 200, 130, 95, 35],
    ] {
        let w = window(limits);
        assert_eq!(w.cut(), Some(60));
        let check = |time| Check {
            window: Some(w),
            ..at(time)
        };
        let ticket = ticket_for("full", 10, 60);
        for (time, expected) in [(59, Offer(candidate().program)), (60, Decision::Stop(Late))] {
            let (mut round, first) = plan(&methods).open(check(10), None);
            assert_eq!(first, Ask(ticket));
            assert_eq!(round.wait_before_ns(), Some(60));
            assert_eq!(
                round.advance(check(time), Returned(&ticket, Some(candidate()))),
                expected
            );
            assert_closed(round);
        }
    }
}

#[test]
fn each_attempt_consumes_only_the_time_actually_spent() {
    let methods = [
        Method {
            id: id("unbounded"),
            slice_ns: None,
        },
        method("preferred", 50),
        method("next", 5),
        method("shorter", 1),
    ];
    let (mut r, first) = pending(&methods);
    assert_eq!(first.method, id("preferred"));
    let original = Candidate {
        program: id("push"),
        ..candidate()
    };
    let second = ticket_for("next", 55, 60);
    assert_eq!(
        r.advance(at(55), Returned(&first, Some(original))),
        Ask(second)
    );
    assert_eq!(
        r.advance(at(55), Returned(&second, Some(candidate()))),
        Offer(candidate().program)
    );
    assert_closed(r);

    let (mut r, first) = pending(&methods[..3]);
    assert_eq!(
        r.advance(at(56), Returned(&first, None)),
        Decision::Stop(Exhausted)
    );
    assert_closed(r);
}

#[test]
fn tightening_preserves_the_ticket_and_survives_a_later_relaxation() {
    let methods = [method("long", 50), method("medium", 6), method("short", 5)];
    let check = Check {
        window: Some(window([100, 80, 20, 200, 130, 95, 70])),
        ..at(15)
    };
    let (mut r, first) = pending(&methods);
    assert_eq!(r.advance(check, Poll), Wait(first));
    assert_eq!(first.until_ns, 60);
    assert_eq!(r.wait_before_ns(), Some(25));
    assert_eq!(r.advance(at(20), Poll), Wait(first));
    assert_eq!(r.wait_before_ns(), Some(25));
    let next = ticket_for("short", 20, 25);
    assert_eq!(r.advance(at(20), Returned(&first, None)), Ask(next));
    assert_eq!(
        r.advance(at(25), Returned(&next, Some(candidate()))),
        Decision::Stop(Late)
    );
    assert_closed(r);

    let (mut r, first) = pending(&methods);
    assert_eq!(r.advance(check, Poll), Wait(first));
    assert_eq!(
        r.advance(at(24), Returned(&first, Some(candidate()))),
        Offer(candidate().program)
    );
}

#[test]
fn loss_of_contact_expires_without_issuing_the_next_ticket() {
    let methods = [method("remote", 8), method("local", 1)];
    let (mut r, first) = pending(&methods);
    assert_eq!(r.wait_before_ns(), Some(18));
    for t in [10, 11, 11, 17] {
        assert_eq!(r.advance(at(t), Poll), Wait(first));
        assert_eq!(r.wait_before_ns(), Some(18));
    }
    assert_eq!(r.advance(at(18), Poll), Decision::Stop(Timeout));
    assert_eq!(
        r.advance(at(19), Returned(&first, Some(candidate()))),
        Decision::Stop(Closed)
    );
    assert_closed(r);
}

#[test]
fn replaying_a_handback_cannot_satisfy_a_different_method() {
    let methods = [method("solve-a", 10), method("solve_a", 10)];
    let (mut r, first) = pending(&methods);
    let next = Ticket {
        method: id("solve_a"),
        ..first
    };
    assert_eq!(r.advance(at(10), Returned(&first, None)), Ask(next));
    assert_eq!(
        r.advance(at(10), Returned(&first, Some(candidate()))),
        Decision::Stop(Mismatch)
    );
    assert_eq!(
        r.advance(at(10), Returned(&next, Some(candidate()))),
        Decision::Stop(Closed)
    );
    assert_closed(r);
}

#[test]
fn live_binding_and_returned_ticket_are_checked_independently() {
    let methods = [method("search", 20)];
    let reject = |ticket: Ticket| {
        let (mut r, _) = pending(&methods);
        assert_eq!(
            r.advance(at(14), Returned(&ticket, Some(candidate()))),
            Decision::Stop(Mismatch)
        );
        assert_closed(r);
    };
    let ticket = ticket_for("search", 10, 30);
    for key in substitutions(id("other")) {
        let check = Check {
            current: Some(key),
            ..at(14)
        };
        let (mut r, _) = pending(&methods);
        assert_eq!(
            r.advance(check, Returned(&ticket, Some(candidate()))),
            Decision::Stop(Obsolete)
        );
        assert_closed(r);
        reject(Ticket { key, ..ticket });
    }
    reject(Ticket {
        method: id("wrong"),
        ..ticket
    });
    reject(Ticket {
        opened_ns: 11,
        ..ticket
    });
    reject(Ticket {
        until_ns: 31,
        ..ticket
    });
}

#[test]
fn mandatory_response_outranks_errors_even_while_waiting() {
    let check = Check {
        required: true,
        now_ns: u64::MAX,
        current: None,
        window: None,
    };
    let invalid = [method("bad", 0)];
    let (r, decision) = plan(&invalid).open(check, Some(candidate()));
    assert_eq!(decision, Required);
    assert_closed(r);
    let methods = [method("search", 20)];
    let (mut r, ticket) = pending(&methods);
    let malformed = Candidate {
        record: Id::default(),
        ..candidate()
    };
    assert_eq!(
        r.advance(check, Returned(&ticket, Some(malformed))),
        Required
    );
    assert_eq!(r.advance(check, Poll), Decision::Stop(Closed));
    assert_closed(r);
}

#[test]
fn revocation_clock_and_missing_window_precede_timeout_or_handback() {
    let methods = [method("search", 20)];
    let missing = Check {
        window: None,
        ..at(30)
    };
    assert_eq!(
        plan(&methods).open(missing, Some(candidate())).1,
        Decision::Stop(Unproved)
    );
    for (check, reason) in [
        (
            Check {
                current: None,
                now_ns: 0,
                ..missing
            },
            Obsolete,
        ),
        (
            Check {
                now_ns: 14,
                ..missing
            },
            Clock,
        ),
        (missing, Unproved),
        (at(30), Timeout),
        (at(60), Late),
    ] {
        let (mut r, ticket) = pending(&methods);
        assert_eq!(r.advance(at(15), Poll), Wait(ticket));
        assert_eq!(
            r.advance(check, Returned(&ticket, Some(candidate()))),
            Decision::Stop(reason)
        );
        assert_closed(r);
    }
}

#[test]
fn even_unused_methods_and_evidence_require_a_valid_plan() {
    let bad = Id::default();
    let first = method("first", 5);
    let p = plan(&[]);
    let invalid = |p: Plan<'_>| {
        let check = Check {
            current: None,
            ..at(10)
        };
        let (r, d) = p.open(check, Some(candidate()));
        assert_eq!(d, Decision::Stop(Invalid));
        assert_closed(r);
    };
    for key in substitutions(bad) {
        invalid(Plan { key, ..p });
    }
    invalid(Plan {
        incumbent: bad,
        ..p
    });
    invalid(Plan {
        evidence: Evidence {
            record: bad,
            ..p.evidence
        },
        ..p
    });
    for last in [
        Method {
            id: bad,
            slice_ns: None,
        },
        Method {
            id: first.id,
            slice_ns: None,
        },
        method("zero", 0),
        method("oversize", MAX_TIME + 1),
    ] {
        invalid(plan(&[first, method("second", 1), last]));
    }
}

#[test]
fn malformed_identifiers_and_times_precede_other_stops() {
    let bad = Id::default();
    let invalid = Decision::Stop(Invalid);
    let methods = [method("search", 20)];
    let p = plan(&methods);
    let ticket = ticket_for("search", 10, 30);
    let reject = |got| {
        let (mut r, _) = pending(&methods);
        assert_eq!(r.advance(at(11), Returned(&got, None)), invalid);
        assert_closed(r);
    };
    for key in substitutions(bad) {
        let check = Check {
            current: Some(key),
            ..at(10)
        };
        assert_eq!(p.open(check, None).1, invalid);
        reject(Ticket { key, ..ticket });
    }
    reject(Ticket {
        method: bad,
        ..ticket
    });
    reject(Ticket {
        opened_ns: u64::MAX,
        ..ticket
    });
    reject(Ticket {
        until_ns: MAX_TIME + 1,
        ..ticket
    });
    for c in [
        Candidate {
            record: bad,
            ..candidate()
        },
        Candidate {
            program: bad,
            ..candidate()
        },
    ] {
        assert_eq!(p.open(at(60), Some(c)).1, invalid);
        let (mut r, ticket) = pending(&methods);
        assert_eq!(r.advance(at(31), Returned(&ticket, Some(c))), invalid);
        assert_closed(r);
    }
}

#[test]
fn malformed_limits_are_distinct_from_a_valid_empty_window() {
    let methods = [method("search", 20)];
    let p = plan(&methods);
    for i in 0..7 {
        let mut fields = [100, 80, 20, 200, 130, 95, 25];
        fields[i] = MAX_TIME + 1;
        let w = window(fields);
        assert_eq!(w.cut(), None);
        let check = Check {
            window: Some(w),
            ..at(10)
        };
        let (mut r, _) = pending(&methods);
        assert_eq!(r.advance(check, Poll), Decision::Stop(Invalid));
        assert_closed(r);
    }
    assert_eq!(
        p.open(at(u64::MAX), Some(candidate())).1,
        Decision::Stop(Invalid)
    );
    for i in [2, 4, 6] {
        let mut fields = [100, 80, 20, 200, 130, 95, 25];
        fields[i] = MAX_TIME;
        let w = window(fields);
        assert_eq!(w.cut(), Some(0));
        let check = Check {
            window: Some(w),
            ..at(0)
        };
        assert_eq!(p.open(check, Some(candidate())).1, Decision::Stop(Late));
    }
}

#[test]
fn last_representable_tick_accepts_only_a_complete_slice() {
    let m = MAX_TIME;
    let check = |t| Check {
        window: Some(window([m, m, 0, m, 0, m, 0])),
        ..at(t)
    };
    let methods = [method("full", m), method("single", 1)];
    for (start, name) in [(0, "full"), (m - 1, "single")] {
        let ticket = ticket_for(name, start, m);
        let (mut r, first) = plan(&methods).open(check(start), None);
        assert_eq!(first, Ask(ticket));
        assert_eq!(r.wait_before_ns(), Some(m));
        assert_eq!(
            r.advance(check(m - 1), Returned(&ticket, Some(candidate()))),
            Offer(candidate().program)
        );
        assert_closed(r);
    }
    assert_eq!(plan(&methods).open(check(m), None).1, Decision::Stop(Late));
}

fn trial(run: &str, optional_calls: u32, [physical, verdict, exit]: [Grade; 3]) -> Trial {
    Trial {
        pair: id("start-plan-prefix"),
        run: id(run),
        optional_calls,
        required_calls: 1,
        physical,
        verdict,
        exit,
    }
}

#[test]
fn no_optional_call_and_no_control_have_distinct_outcomes() {
    let unasked = trial("main", 0, [Fail; 3]);
    let asked = Trial {
        optional_calls: 1,
        ..unasked
    };
    for (main, expected) in [(unasked, Impact::Unasked), (asked, Impact::Unknown)] {
        assert_eq!(
            main.compare(None),
            Ok(Comparison {
                physical: expected,
                confirmation: expected,
                exit: expected,
            })
        );
    }
    let off = trial("control", 0, [Fail; 3]);
    assert_eq!(unasked.compare(Some(off)), Err(PairError::Unexpected));
}

#[test]
fn changed_start_reused_run_and_active_control_are_not_pairs() {
    let main = trial("main", 1, [Pass; 3]);
    let off = trial("control", 0, [Fail; 3]);
    for bad in [
        Trial {
            pair: id("other-prefix"),
            ..off
        },
        Trial {
            run: main.run,
            ..off
        },
        Trial {
            run: Id::default(),
            ..off
        },
    ] {
        assert_eq!(main.compare(Some(bad)), Err(PairError::Identity));
    }
    for bad in [
        Trial {
            pair: Id::default(),
            ..main
        },
        Trial {
            run: Id::default(),
            ..main
        },
    ] {
        assert_eq!(bad.compare(None), Err(PairError::Identity));
    }
    let active = Trial {
        optional_calls: 1,
        ..off
    };
    assert_eq!(main.compare(Some(active)), Err(PairError::NotDisabled));
}

#[test]
fn compare_physical_confirmation_and_exit_once_per_start() {
    use Impact::{Both, Gain, Loss, Neither, Unknown as Missing};
    for (on, off, [physical, confirmation, exit]) in [
        (
            [Pass, Fail, Fail],
            [Fail, Pass, Pass],
            [Gain, Neither, Loss],
        ),
        (
            [Pass, Unknown, Pass],
            [Pass, Pass, Fail],
            [Both, Missing, Gain],
        ),
        (
            [Fail, Unknown, Unknown],
            [Pass, Pass, Pass],
            [Loss, Loss, Missing],
        ),
        (
            [Unknown, Fail, Pass],
            [Pass, Pass, Pass],
            [Missing, Loss, Both],
        ),
        (
            [Pass, Pass, Fail],
            [Pass, Fail, Fail],
            [Both, Gain, Neither],
        ),
        (
            [Fail, Pass, Pass],
            [Fail, Fail, Pass],
            [Neither, Neither, Both],
        ),
    ] {
        let control = trial("off", 0, off);
        let expected = Comparison {
            physical,
            confirmation,
            exit,
        };
        for optional_calls in [1, u32::MAX] {
            let mut enabled = trial("on", optional_calls, on);
            enabled.required_calls = 0;
            assert_eq!(enabled.compare(Some(control)), Ok(expected));
        }
    }
}
