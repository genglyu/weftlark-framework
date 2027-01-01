//! Routine 1 without a JSON adapter, allocator, device or execution privileges.
#![no_std]

use weftlark::routine::{
    Action, Approach, Decision, Event, Evidence, Finding, Findings, Machine, Node, Primitive,
    Program, Reading, Reason, Run, State, Step, Test,
};
use weftlark::{
    Buffer, Check, Digest, Error, Id, Inline, Key, MAX_TIME, Observe, Proposal, Stamp, Values,
    Write,
};

fn id(name: &str) -> Id {
    Id::new(name).unwrap()
}

fn run() -> Run {
    Run {
        id: id("attempt.7"),
        writer: id("driver"),
        key: Key {
            resource: id("axis"),
            task: id("pick"),
            generation: 7,
        },
        clock: id("mono"),
        context: id("jig"),
        starts_ns: 10,
        deadline_ns: 100,
        initial: Values::from_slice(&[0]).unwrap(),
    }
}

const GATE: Node = Node::If {
    input: 1,
    at_least: 5,
    yes: 1,
    no: 4,
};
const CALL: Node = Node::Call {
    action: 0,
    pass: 0,
    fail: 2,
};
// A failed local goal goes to a second invocation of the very same primitive.
// Its continuation is different. Selection always needs a fresh input frame.
const NODES: [Node; 5] = [
    GATE,
    CALL,
    Node::Call {
        action: 0,
        pass: 3,
        fail: 4,
    },
    Node::Finish,
    Node::Ask,
];

fn tests<const N: usize>() -> [Test; N] {
    core::array::from_fn(|i| Test {
        source: Id::handle(i),
        unit: id("mm"),
        min: 4,
        max: 8,
    })
}

fn action(slots: &[Test]) -> Action<'_, Approach> {
    let (execution, outcome) = slots.split_at(slots.len() / 2);
    Action {
        primitive: Approach {
            target: Values::from_slice(&[20]).unwrap(),
            step: Values::from_slice(&[7]).unwrap(),
        },
        criterion: id("contact"),
        execution,
        outcome,
    }
}

fn program<'a, P>(actions: &'a [Action<'a, P>]) -> Program<'a, P> {
    Program {
        inputs: 2,
        actions,
        nodes: &NODES,
        limit: 3,
        tick_ns: 2,
        ttl_ns: 10,
        wait_ns: 20,
    }
}

fn machine<'a>(actions: &'a [Action<'a, Approach>], originals: &'a mut [Digest]) -> Machine<'a> {
    Machine::start(program(actions), run(), originals).unwrap()
}

fn stamp(t: u64) -> Stamp {
    Stamp {
        clock: id("mono"),
        context: id("jig"),
        sampled_ns: t,
        error_ns: 0,
    }
}

fn frame(n: u32, t: u64) -> Observe {
    Observe {
        stamp: stamp(t),
        sample: n,
        values: Values::from_slice(&[-1, 5]).unwrap(),
        clear: true,
    }
}

fn dispatch(seq: u32, t: u64, value: i32) -> Write {
    Write {
        key: run().key,
        seq,
        starts_ns: t,
        ends_ns: t + 2,
        values: Values::from_slice(&[value]).unwrap(),
    }
}

fn measurements<const N: usize>(t: u64, first: u8) -> [Option<Reading>; N] {
    core::array::from_fn(|i| {
        Some(Reading {
            source: Id::handle(i),
            unit: id("mm"),
            stamp: stamp(t),
            value: 4,
            proof: [first + i as u8; 32],
        })
    })
}

fn evidence(seq: u32, readings: &[Option<Reading>]) -> Evidence<'_> {
    Evidence {
        run: run().id,
        key: run().key,
        seq,
        criterion: id("contact"),
        readings,
    }
}

fn plain(decision: Decision) -> Step {
    Step {
        decision,
        findings: None,
    }
}

fn assessed(execution: Finding, outcome: Finding, decision: Decision) -> Step {
    Step {
        decision,
        findings: Some(Findings { execution, outcome }),
    }
}

fn propose(m: &mut Machine<'_>) {
    let s = m.advance(11, Event::Sense(&frame(1, 11)));
    assert!(matches!(s.decision, Decision::Call { action: 0, .. }));
    assert_eq!(m.state(), State::Proposed);
}

fn written(m: &mut Machine<'_>) {
    propose(m);
    assert_eq!(
        m.advance(12, Event::Written(Some((run().id, &dispatch(1, 12, 7))))),
        plain(Decision::Wait)
    );
    assert_eq!(m.state(), State::Written);
}

#[test]
fn selection_dispatch_and_outcome_have_separate_state_transitions() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    let mut ids = [[0; 32]; 4];
    let mut m = machine(&actions, &mut ids);
    assert_eq!(m.state(), State::Ready);
    assert_eq!(m.calls(), 0);
    let mut path = [usize::MAX; 2];
    let mut len = 0;
    let s = m.advance_with(11, Event::Sense(&frame(9, 10)), |node| {
        path[len] = node;
        len += 1;
    });
    assert_eq!(path, [0, 1]);
    assert_eq!(
        s,
        plain(Decision::Call {
            action: 0,
            proposal: Proposal {
                seq: 1,
                sample: 9,
                values: Values::from_slice(&[7]).unwrap(),
                expires_ns: 20,
            }
        })
    );
    assert_eq!(m.calls(), 1);
    assert_eq!(m.previous().as_slice(), [0]);
    assert_eq!(m.advance(12, Event::Tick), plain(Decision::Idle));
    assert_eq!(
        m.advance(12, Event::Written(Some((run().id, &dispatch(1, 12, 7))))),
        plain(Decision::Wait)
    );
    assert_eq!(m.previous().as_slice(), [7]);
    assert_eq!(m.advance(13, Event::Tick), plain(Decision::Idle));
    let mut readings = measurements::<2>(14, 1);
    readings[1].as_mut().unwrap().value = 9;
    assert_eq!(
        m.advance(15, Event::Effect(Some(evidence(1, &readings)))),
        assessed(Finding::Pass, Finding::Fail, Decision::Next(2))
    );
    assert_eq!(m.state(), State::Ready);
    assert_eq!(m.advance(16, Event::Tick), plain(Decision::Idle));
    let s = m.advance_with(16, Event::Sense(&frame(10, 15)), |i| assert_eq!(i, 2));
    assert_eq!(
        s,
        plain(Decision::Call {
            action: 0,
            proposal: Proposal {
                seq: 2,
                sample: 10,
                values: Values::from_slice(&[14]).unwrap(),
                expires_ns: 25,
            }
        })
    );
    assert_eq!(m.previous().as_slice(), [7]);
    assert_eq!(
        m.advance(17, Event::Written(Some((run().id, &dispatch(2, 17, 14))))),
        plain(Decision::Wait)
    );
    assert_eq!(
        m.advance(
            19,
            Event::Effect(Some(evidence(2, &measurements::<2>(19, 3))))
        ),
        assessed(Finding::Pass, Finding::Pass, Decision::Finish)
    );
    assert_eq!(m.state(), State::Finish);
    assert_eq!(m.advance(0, Event::Stop), plain(Decision::Ignored));
    assert_eq!(
        m.advance(20, Event::Sense(&frame(11, 20))),
        plain(Decision::Ignored)
    );
    assert_eq!(m.calls(), 2);
    assert_eq!(m.previous().as_slice(), [14]);
}

#[test]
fn every_receipt_field_is_bound_and_a_rejected_write_never_updates_previous() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    for fault in 0..10 {
        let mut ids = [[0; 32]; 2];
        let mut m = machine(&actions, &mut ids);
        propose(&mut m);
        let mut w = dispatch(1, 12, 7);
        let mut run_id = run().id;
        match fault {
            0 => run_id = id("attempt.8"),
            1 => w.key.resource = id("other"),
            2 => w.key.task = id("place"),
            3 => w.key.generation -= 1,
            4 => w.seq += 1,
            5 => w.starts_ns -= 1,
            6 => w.ends_ns += 1,
            7 => w.values.as_mut_slice()[0] = 8,
            8 => w.values = Values::from_slice(&[7, 0]).unwrap(),
            _ => {}
        }
        let report = (fault != 9).then_some((run_id, &w));
        assert_eq!(
            m.advance(12, Event::Written(report)),
            plain(Decision::Ask(Reason::Mismatch)),
            "fault {fault}"
        );
        assert_eq!(m.state(), State::Ask);
        assert_eq!(
            m.advance(12, Event::Written(Some((run().id, &dispatch(1, 12, 7))))),
            plain(Decision::Ignored)
        );
        assert_eq!(
            m.advance(13, Event::Sense(&frame(2, 13))),
            plain(Decision::Ignored)
        );
        assert_eq!(m.calls(), 1);
        assert_eq!(m.previous().as_slice(), [0]);
    }
}

#[test]
fn effects_cannot_cross_runs_commands_or_evidence_slots() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    for fault in 0..11 {
        let mut ids = [[0; 32]; 2];
        let mut m = machine(&actions, &mut ids);
        written(&mut m);
        let mut reads = measurements::<3>(14, 1);
        // A missing binding or duplicate original outranks a bad timestamp.
        reads[0].as_mut().unwrap().stamp = stamp(13);
        match fault {
            0 => reads.swap(0, 1),
            1 => reads[1].as_mut().unwrap().unit = id("cm"),
            2 => reads[1].as_mut().unwrap().proof = [1; 32],
            _ => {}
        }
        let mut report = evidence(1, &reads[..2]);
        match fault {
            3 => report.run = id("attempt.9"),
            4 => report.key.resource = id("other"),
            5 => report.key.task = id("place"),
            6 => report.key.generation += 1,
            7 => report.seq += 1,
            8 => report.criterion = id("other"),
            9 => report.readings = &reads,
            _ => {}
        }
        assert_eq!(
            m.advance(14, Event::Effect((fault != 10).then_some(report))),
            plain(Decision::Ask(Reason::Mismatch)),
            "fault {fault}"
        );
        assert_eq!(m.previous().as_slice(), [7]);
    }
}

#[test]
fn the_two_sensor_groups_are_assessed_independently_before_taking_an_edge() {
    use Finding::*;
    let slots = tests::<6>();
    let actions = [action(&slots)];
    let grade = |group: &[Option<Reading>]| {
        let passed = group.iter().flatten().filter(|r| r.value == 8).count();
        let failed = group.iter().flatten().filter(|r| r.value == 3).count();
        match (passed, failed) {
            (3, 0) => Pass,
            (0, 3) => Fail,
            (0, _) | (_, 0) => Unknown,
            _ => Conflict,
        }
    };
    // Three readings per question, each missing, at the inclusive upper bound
    // or just below the lower bound. A split vote cannot be hidden by a gap.
    for mut code in 0..729 {
        let mut reads = measurements::<6>(14, 1);
        for item in &mut reads {
            match code % 3 {
                0 => *item = None,
                1 => item.as_mut().unwrap().value = 8,
                _ => item.as_mut().unwrap().value = 3,
            }
            code /= 3;
        }
        let (exec, goal) = (grade(&reads[..3]), grade(&reads[3..]));
        let decision = match (exec, goal) {
            (Conflict, _) | (_, Conflict) => Decision::Ask(Reason::Conflict),
            (Fail, _) => Decision::Ask(Reason::Unexecuted),
            (Unknown, _) | (_, Unknown) => Decision::Ask(Reason::Unknown),
            (Pass, Pass) => Decision::Next(0),
            (Pass, Fail) => Decision::Next(2),
        };
        let mut ids = [[0; 32]; 6];
        let mut m = machine(&actions, &mut ids);
        written(&mut m);
        let report = m.advance(14, Event::Effect(Some(evidence(1, &reads))));
        assert_eq!(report, assessed(exec, goal, decision));
    }
}

fn denied(step: Step, reason: Reason) {
    assert_eq!(step, plain(Decision::Ask(reason)));
}

#[test]
fn clock_stop_deadline_timeout_and_order_do_not_refresh_each_other() {
    use Reason::*;
    let slots = tests::<2>();
    let actions = [action(&slots)];
    for phase in [State::Ready, State::Proposed, State::Written] {
        let (at, expiry, cause) = match phase {
            State::Ready => (10, 30, Timeout),
            State::Proposed => (11, 19, Window),
            State::Written => (12, 34, Timeout),
            _ => unreachable!(),
        };
        let repeat = frame(2, at);
        for (now, event, reason) in [
            (at - 1, Event::Stop, Clock),
            (u64::MAX, Event::Tick, Clock),
            (100, Event::Stop, Stopped),
            (100, Event::Written(None), Deadline),
            (expiry, Event::Tick, cause),
            (
                at,
                if phase == State::Ready {
                    Event::Written(None)
                } else {
                    Event::Sense(&repeat)
                },
                Order,
            ),
        ] {
            let mut m = machine(&actions, &mut []);
            if phase == State::Written {
                written(&mut m)
            } else if phase == State::Proposed {
                propose(&mut m)
            }
            assert_eq!(m.state(), phase);
            if now == expiry {
                assert_eq!(m.advance(expiry - 1, Event::Tick), plain(Decision::Idle));
            }
            denied(m.advance(now, event), reason);
            assert_eq!(m.advance(at, Event::Tick), plain(Decision::Ignored));
            assert_eq!(m.state(), State::Ask);
        }
    }
}

#[test]
fn receipt_and_effect_are_single_use_and_neither_is_a_new_observation() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    let write = dispatch(1, 12, 7);
    let readings = measurements::<2>(14, 1);
    for repeated in 0..3 {
        let mut ids = [[0; 32]; 4];
        let mut m = machine(&actions, &mut ids);
        written(&mut m);
        let report = || Event::Effect(Some(evidence(1, &readings)));
        if repeated == 0 {
            denied(
                m.advance(12, Event::Written(Some((run().id, &write)))),
                Reason::Order,
            );
        } else {
            assert_eq!(m.advance(14, report()).decision, Decision::Next(0));
            if repeated == 1 {
                denied(m.advance(14, report()), Reason::Order);
            } else {
                denied(m.advance(14, Event::Sense(&frame(1, 14))), Reason::Sample);
            }
        }
        assert_eq!(m.calls(), 1);
        assert_eq!(m.previous().as_slice(), [7]);
        assert_eq!(m.state(), State::Ask);
    }
}

#[test]
fn every_original_needs_one_slot_and_cannot_be_replayed_under_a_different_role() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    for (size, first, expected) in [(3, 3, Reason::Capacity), (4, 2, Reason::Mismatch)] {
        let mut ids = [[0; 32]; 4];
        let mut m = machine(&actions, &mut ids[..size]);
        written(&mut m);
        let originals = measurements::<2>(14, 1);
        let next = Event::Effect(Some(evidence(1, &originals)));
        assert_eq!(m.advance(14, next).decision, Decision::Next(0));
        let _ = m.advance(15, Event::Sense(&frame(2, 15)));
        let _ = m.advance(16, Event::Written(Some((run().id, &dispatch(2, 16, 14)))));
        let read = measurements::<2>(18, first);
        denied(
            m.advance(18, Event::Effect(Some(evidence(2, &read)))),
            expected,
        );
        assert_eq!(m.state(), State::Ask);
        assert_eq!(m.previous().as_slice(), [14]);
        assert_eq!(m.calls(), 2);
    }
    let mut m = machine(&actions, &mut []);
    written(&mut m);
    let none = evidence(1, &[None, None]);
    assert_eq!(
        m.advance(14, Event::Effect(Some(none))),
        assessed(
            Finding::Unknown,
            Finding::Unknown,
            Decision::Ask(Reason::Unknown)
        )
    );
}

#[test]
fn uncertainty_and_expiry_apply_to_the_original_frame_and_to_each_sensor() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    for bad in [
        Stamp {
            clock: id("other"),
            ..stamp(14)
        },
        Stamp {
            context: id("other"),
            ..stamp(14)
        },
        Stamp {
            error_ns: u64::MAX,
            ..stamp(14)
        },
        stamp(u64::MAX),
        Stamp {
            error_ns: 1,
            ..stamp(15)
        }, // latest possible acquisition is 16
    ] {
        let mut m = machine(&actions, &mut []);
        let mut input = frame(1, 14);
        input.stamp = bad;
        input.clear = false;
        denied(m.advance(15, Event::Sense(&input)), Reason::Sample);
        let mut ids = [[0; 32]; 2];
        let mut m = machine(&actions, &mut ids);
        written(&mut m);
        let mut reads = measurements::<2>(14, 1);
        reads[1].as_mut().unwrap().stamp = bad;
        denied(
            m.advance(15, Event::Effect(Some(evidence(1, &reads)))),
            Reason::Sample,
        );
    }
    for (at, target, err, valid) in [
        (16, 14, 1, false),
        (16, 15, 1, true),
        (23, 15, 1, true),
        (24, 15, 1, false),
    ] {
        let mut ids = [[0; 32]; 2];
        let mut m = machine(&actions, &mut ids);
        written(&mut m);
        let mut reads = measurements::<2>(at, 1);
        reads[0].as_mut().unwrap().stamp = Stamp {
            error_ns: err,
            ..stamp(target)
        };
        let s = m.advance(at, Event::Effect(Some(evidence(1, &reads))));
        if valid {
            assert_eq!(s.decision, Decision::Next(0));
        } else {
            denied(s, Reason::Sample);
        }
    }
}

#[test]
fn a_call_must_fit_strictly_before_all_three_deadlines() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    for (deadline, ttl, wait, expires) in [(100, 10, 20, 21), (100, 30, 12, 22), (23, 30, 20, 23)] {
        let mut p = program(&actions);
        p.ttl_ns = ttl;
        p.wait_ns = wait;
        let mut m = Machine::start(
            p,
            Run {
                deadline_ns: deadline,
                ..run()
            },
            &mut [],
        )
        .unwrap();
        let mut input = frame(1, 12);
        input.stamp.error_ns = 1;
        let call = m.advance(expires - 3, Event::Sense(&input));
        let Decision::Call { proposal, .. } = call.decision else {
            panic!()
        };
        assert_eq!(proposal.expires_ns, expires);
        assert_eq!(m.advance(expires - 3, Event::Tick), plain(Decision::Idle));
        denied(m.advance(expires - 2, Event::Written(None)), Reason::Window);
    }
    let mut m = machine(&actions, &mut []);
    denied(m.advance(18, Event::Sense(&frame(1, 10))), Reason::Window);
    assert_eq!(m.calls(), 0);
}

#[test]
fn large_clocks_and_sequences_do_not_wrap() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    let mut p = program(&actions);
    p.limit = u32::MAX;
    p.ttl_ns = MAX_TIME;
    p.wait_ns = MAX_TIME;
    let t = MAX_TIME - 5;
    let mut ids = [[0; 32]; 2];
    let mut m = Machine::start(
        p,
        Run {
            starts_ns: t,
            deadline_ns: MAX_TIME,
            ..run()
        },
        &mut ids,
    )
    .unwrap();
    let first = m.advance(t, Event::Sense(&frame(u32::MAX, t)));
    let Decision::Call { proposal, .. } = first.decision else {
        panic!()
    };
    assert_eq!(
        (proposal.sample, proposal.seq, proposal.expires_ns),
        (u32::MAX, 1, MAX_TIME)
    );
    assert_eq!(
        m.advance(t, Event::Written(Some((run().id, &dispatch(1, t, 7))))),
        plain(Decision::Wait)
    );
    let reads = measurements::<2>(t + 2, 1);
    assert_eq!(
        m.advance(t + 2, Event::Effect(Some(evidence(1, &reads))))
            .decision,
        Decision::Next(0)
    );
    denied(
        m.advance(t + 2, Event::Sense(&frame(1, t + 2))),
        Reason::Sample,
    );
    assert_eq!(m.calls(), 1);
}

#[test]
fn call_budget_never_suppresses_a_later_block_or_terminal_decision() {
    let slots = tests::<2>();
    let actions = [action(&slots)];
    for (change, reason) in [
        (0, Reason::Limit),
        (1, Reason::Blocked),
        (2, Reason::Rule),
        (3, Reason::Sample),
        (4, Reason::Sample),
    ] {
        let mut p = program(&actions);
        p.limit = 1;
        let mut ids = [[0; 32]; 2];
        let mut m = Machine::start(p, run(), &mut ids).unwrap();
        written(&mut m);
        let reads = measurements::<2>(14, 1);
        assert_eq!(
            m.advance(16, Event::Effect(Some(evidence(1, &reads))))
                .decision,
            Decision::Next(0)
        );
        let mut second = frame(2, 16);
        match change {
            1 => second.clear = false,
            2 => second.values.as_mut_slice()[1] = 4,
            3 => second.values = Values::default(),
            4 => second.stamp = stamp(15),
            _ => {}
        }
        denied(m.advance(16, Event::Sense(&second)), reason);
        assert_eq!(m.calls(), 1);
    }
}

#[test]
fn invalid_runs_and_unreachable_table_entries_are_rejected_at_install() {
    let slots = tests::<2>();
    for i in 0..24 {
        let mut a = action(&slots);
        let mut r = run();
        let mut nodes = NODES;
        nodes[0] = Node::Finish;
        match i {
            0 => r.key.task = Id::default(),
            1 => r.key.resource = Id::default(),
            2 => r.key.generation = 0,
            3 => r.id = Id::default(),
            4 => r.writer = Id::default(),
            5 => r.clock = Id::default(),
            6 => r.context = Id::default(),
            7 => r.starts_ns = r.deadline_ns,
            8 => r.deadline_ns = MAX_TIME + 1,
            9 => r.initial = Values::default(),
            10 => a.primitive.target = Values::default(),
            11 => a.primitive.step.as_mut_slice()[0] = -1,
            12 => a.criterion = Id::default(),
            13 => a.execution = &[],
            14 => a.outcome = &[],
            15 => {
                nodes[1] = Node::Call {
                    action: usize::MAX,
                    pass: 1,
                    fail: 1,
                }
            }
            16 => {
                nodes[1] = Node::Call {
                    action: 0,
                    pass: 1,
                    fail: 5,
                }
            }
            17 => {
                nodes[1] = Node::If {
                    input: 0,
                    at_least: 0,
                    yes: 2,
                    no: 1,
                }
            }
            18 => {
                nodes[1] = Node::If {
                    input: 2,
                    at_least: 0,
                    yes: 2,
                    no: 2,
                }
            }
            _ => {}
        }
        let actions = [a];
        let mut p = program(&actions);
        p.nodes = &nodes;
        match i {
            19 => p.tick_ns = 0,
            20 => p.ttl_ns = p.tick_ns,
            21 => p.wait_ns = p.tick_ns,
            22 => p.limit = 0,
            23 => p.ttl_ns = MAX_TIME + 1,
            _ => {}
        }
        assert_eq!(
            Machine::start(p, r, &mut []).err(),
            Some(Error::InvalidProfile),
            "{i}"
        );
    }
}

#[test]
fn source_identity_outweighs_distinct_units_slots_and_criteria() {
    for invalid in 0..6 {
        let mut slots = tests::<4>();
        match invalid {
            0 => slots[1].source = slots[0].source,
            1 => slots[3].source = slots[1].source,
            2 => slots[3].source = run().writer,
            3 => slots[3].source = Id::default(),
            4 => slots[3].unit = Id::default(),
            _ => slots[3].min = 9,
        }
        slots[0].unit = id("um");
        let actions = [action(&slots)];
        assert_eq!(
            Machine::start(program(&actions), run(), &mut []).err(),
            Some(Error::InvalidProfile)
        );
    }
}

#[test]
fn approach_matches_wide_integer_arithmetic_across_the_signed_range() {
    let edge = [i32::MIN, i32::MIN + 1, -1, 0, 1, i32::MAX - 1, i32::MAX];
    for from in edge {
        for to in edge {
            for bound in [0, 1, 1024, i32::MAX] {
                let action = Approach::<Inline> {
                    target: Values::from_slice(&[to]).unwrap(),
                    step: Values::from_slice(&[bound]).unwrap(),
                };
                let previous = Values::from_slice(&[from]).unwrap();
                let actual = action.propose(&previous, &frame(1, 10)).unwrap();
                let delta = i64::from(to) - i64::from(from);
                let step = i64::from(bound);
                assert_eq!(
                    i64::from(actual.as_slice()[0]),
                    i64::from(from) + delta.clamp(-step, step)
                );
            }
        }
    }
}

#[test]
fn zero_inputs_and_more_than_a_machine_word_of_axes_fit_caller_storage() {
    type Width = Inline<129, 0>;
    let slots = tests::<2>();
    let actions = [Action {
        primitive: Approach::<Width> {
            target: Values::from_slice(&[i32::MIN; 129]).unwrap(),
            step: Values::collect((0..129).map(|i| i * 2)).unwrap(),
        },
        criterion: id("move"),
        execution: &slots[..1],
        outcome: &slots[1..],
    }];
    let mut p = program(&actions);
    p.inputs = 0;
    p.nodes = &[Node::Call {
        action: 0,
        pass: 0,
        fail: 0,
    }];
    let base = run();
    let r = Run::<Width> {
        id: base.id,
        writer: base.writer,
        key: base.key,
        clock: base.clock,
        context: base.context,
        starts_ns: 10,
        deadline_ns: 100,
        initial: Values::from_slice(&[i32::MAX; 129]).unwrap(),
    };
    let mut m = Machine::start(p, r, &mut []).unwrap();
    let sample = Observe::<Width> {
        sample: 1,
        stamp: stamp(10),
        clear: true,
        values: Values::default(),
    };
    let Decision::Call { proposal, .. } = m.advance(10, Event::Sense(&sample)).decision else {
        panic!()
    };
    assert_eq!(proposal.values.len(), 129);
    assert_eq!(proposal.values.as_slice()[0], i32::MAX);
    assert_eq!(proposal.values.as_slice()[128], i32::MAX - 256);
}

struct Broken(bool);
impl Primitive<Inline> for Broken {
    fn valid(&self, inputs: usize, axes: usize) -> bool {
        inputs == 2 && axes == 1
    }
    fn propose(&self, _: &Values, _: &Observe) -> Check<Values> {
        if self.0 {
            Err(Error::Blocked)
        } else {
            Ok(Values::default())
        }
    }
}

#[test]
fn a_faulty_extension_cannot_bypass_dimensions_or_consume_a_sequence() {
    let slots = tests::<2>();
    for error in [true, false] {
        let actions = [Action {
            primitive: Broken(error),
            criterion: id("close"),
            execution: &slots[..1],
            outcome: &slots[1..],
        }];
        let mut m = Machine::start(program(&actions), run(), &mut []).unwrap();
        denied(
            m.advance(11, Event::Sense(&frame(1, 11))),
            Reason::Primitive,
        );
        assert_eq!(m.calls(), 0);
        assert_eq!(m.state(), State::Ask);
        assert_eq!(m.previous().as_slice(), [0]);
    }
}

mod common;

#[test]
fn only_the_original_resource_may_accept_and_commit_a_candidate() {
    use core::cell::Cell;
    use weftlark::{Cause, Event as Base, Outcome, Phase, Platform, Resource, Role, Signal};

    struct Recorder<'a>(&'a Cell<u32>);
    impl Platform for Recorder<'_> {
        fn try_write(&mut self, w: Write) -> bool {
            assert_eq!(w, dispatch(1, 12, 7));
            self.0.set(self.0.get() + 1);
            true
        }
        fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
    }

    let slots = tests::<2>();
    let actions = [action(&slots)];
    for (max_step, upper, refusal) in [
        (6, 50, Some(Error::StepLimit)),
        (20, 6, Some(Error::OutOfScope)),
        (7, 7, None),
    ] {
        let writes = Cell::new(0);
        let (mut profile, _, mut grant) = common::setup("axis");
        profile.context = run().context;
        profile.inputs = weftlark::Axes::from_slice(&[
            Signal {
                name: id("left"),
                unit: id("mm"),
            },
            Signal {
                name: id("right"),
                unit: id("mm"),
            },
        ])
        .unwrap();
        profile.axes.as_mut_slice()[0].max_step = max_step;
        grant.context = profile.context;
        grant.upper.as_mut_slice()[0] = upper;
        grant.deadline_ns = run().deadline_ns;
        let key = run().key;
        let mut lane = Resource::bind(profile, Recorder(&writes)).unwrap();
        lane.receive(10, Role::Issuer, key, &Base::Delegate(grant))
            .unwrap();
        let obs = frame(1, 11);
        lane.receive(11, Role::Observer, key, &Base::Observe(obs))
            .unwrap();
        let mut ids = [[0; 32]; 2];
        let mut p = program(&actions);
        p.nodes = &[
            Node::Call {
                action: 0,
                pass: 1,
                fail: 1,
            },
            Node::Finish,
        ];
        let mut m = Machine::start(p, run(), &mut ids).unwrap();
        let Decision::Call { proposal, .. } = m.advance(11, Event::Sense(&obs)).decision else {
            panic!()
        };
        assert_eq!(
            lane.receive(11, Role::Provider, key, &Base::Propose(proposal))
                .err(),
            refusal
        );
        assert_eq!(writes.get(), 0);
        let commit = Base::Commit(1);
        assert_eq!(
            lane.receive(12, Role::Provider, key, &commit),
            Err(Error::WrongRole)
        );
        let result = lane.receive(12, Role::Writer, key, &commit);
        if refusal.is_some() {
            assert_eq!(result, Err(Error::NoCandidate));
            denied(m.advance(12, Event::Written(None)), Reason::Mismatch);
            assert_eq!(writes.get(), 0);
            continue;
        }
        let w = result.unwrap().unwrap();
        assert_eq!(
            lane.receive(12, Role::Writer, key, &commit),
            Err(Error::NoCandidate)
        );
        let _ = m.advance(12, Event::Written(Some((run().id, &w))));
        lane.receive(13, Role::Device, key, &Base::Ack(1)).unwrap();
        assert_eq!(m.state(), State::Written);
        let reads = measurements::<2>(14, 1);
        assert_eq!(
            m.advance(14, Event::Effect(Some(evidence(1, &reads))))
                .decision,
            Decision::Finish
        );
        assert_eq!(writes.get(), 1);
        assert_eq!(lane.status().phase, Phase::Running);
        assert_eq!(lane.status().outcome, Outcome::Unknown);
    }
}

// Host-only unwind check. Embedded builds abort instead of resuming the machine.
#[cfg(all(test, panic = "unwind"))]
#[test]
fn an_interrupted_path_observer_cannot_resume_at_a_later_call() {
    extern crate std;
    use std::panic::{AssertUnwindSafe, catch_unwind};
    let slots = tests::<2>();
    let actions = [action(&slots)];
    let mut m = machine(&actions, &mut []);
    let trap = catch_unwind(AssertUnwindSafe(|| {
        let _ = m.advance_with(11, Event::Sense(&frame(1, 11)), |i| assert_ne!(i, 1));
    }));
    assert!(trap.is_err());
    assert_eq!(m.state(), State::Ask);
    assert_eq!(m.calls(), 0);
    let mut next = frame(2, 12);
    next.values.as_mut_slice()[1] = 4;
    assert_eq!(m.advance(12, Event::Sense(&next)), plain(Decision::Ignored));
}
