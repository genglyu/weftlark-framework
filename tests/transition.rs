//! Final checks on a locked, single-writer endpoint.
mod common;
use common::{id, setup};
use std::cell::Cell;
use weftlark::{
    transition::{
        Branch, Decision, Delay, Error as MonitorError, Findings, GuardError, Hazard, Intent,
        Reply, Window,
    },
    *,
};

const W: Window = Window {
    opened_ns: 10,
    until_ns: 44,
    limit_ns: 50,
    deadline_ns: 120,
    tick_ns: 2,
    ttl_ns: 10,
    review_ns: 10,
    transfer_ns: 6,
    recovery_ns: 12,
};
const PASS: Findings = Findings {
    recovery: Grade::Pass,
    maintain: Grade::Pass,
    entry: Grade::Pass,
    path: Grade::Pass,
    release: Grade::Pass,
    evidence: [4; 32],
};
const REPLY: Reply = Reply {
    intent: [3; 32],
    recommend: true,
    arrived_ns: 17,
};

#[derive(Default)]
struct Device {
    writes: Vec<Write>,
    barriers: Vec<(u64, Phase, Cause)>,
    reject: bool,
}
impl Platform for Device {
    fn try_write(&mut self, write: Write) -> bool {
        if self.reject {
            return false;
        }
        self.writes.push(write);
        true
    }
    fn barrier(&mut self, _: Key, at: u64, phase: Phase, cause: Cause) {
        self.barriers.push((at, phase, cause));
    }
}

fn route(by: Role) -> Route {
    Route {
        binding_id: [1; 32],
        origin: Origin {
            world: World::Simulation,
            run: id("trial.1"),
            source: match by {
                Role::Observer => Source::Measurement,
                Role::Advisor => Source::Forecast,
                _ => Source::Local,
            },
        },
        by,
    }
}

fn open(d: &mut Device) -> (Endpoint<&mut Device>, Intent) {
    let (profile, key, grant) = setup("arm");
    let pin = route(Role::Issuer);
    let mut ep = Installation {
        release_id: [2; 32],
        binding_id: pin.binding_id,
        scope: Scope::new(pin.origin.world, pin.origin.run).unwrap(),
        profile,
    }
    .open(d)
    .unwrap();
    ep.deliver(pin, key, &Event::Delegate(grant), || 1).unwrap();
    let intent = Intent {
        id: REPLY.intent,
        pin: pin.binding_id,
        run: pin.origin.run,
        key,
        clock: profile.clock,
        goal: grant.goal,
        source: id("steady"),
        target: id("follow"),
        window: W,
    };
    (ep, intent)
}

fn observe(sample: u32, t: u64) -> Event {
    Event::Observe(Observe {
        stamp: Stamp {
            clock: id("mono"),
            context: id("M12"),
            sampled_ns: t,
            error_ns: 0,
        },
        sample,
        clear: true,
        values: Values::from_slice(&[0]).unwrap(),
    })
}
fn command(n: u32) -> Proposal {
    Proposal {
        seq: n,
        sample: n,
        expires_ns: 60,
        values: Values::from_slice(&[n as i32]).unwrap(),
    }
}

#[test]
fn one_writer_through_the_switch_no_automatic_success() {
    let mut d = Device::default();
    let (mut ep, q) = open(&mut d);
    let t = Cell::new(10);
    let mut guard = q.bind(&mut ep, || t.get()).unwrap();
    assert_eq!(guard.next_review(), Some(20));
    for (sample, at, reply, branch, want) in [
        (
            1,
            14,
            None,
            Branch::Maintain,
            Decision::Keep(Delay::Pending),
        ),
        (
            2,
            17,
            Some(REPLY),
            Branch::Maintain,
            Decision::Keep(Delay::Reobserve),
        ),
        (3, 20, None, Branch::Transfer, Decision::Offer),
    ] {
        t.set(at);
        guard
            .forward(route(Role::Observer), q.key, &observe(sample, at))
            .unwrap();
        assert_eq!(guard.preview(reply, Some((sample, PASS))), Ok(want));
        guard.propose(branch, command(sample)).unwrap();
        assert_eq!(
            guard.forward(route(Role::Writer), q.key, &Event::Commit(sample)),
            Err(GuardError::ReservedOperation)
        );
        let (decision, write) = guard.commit(reply, Some((sample, PASS))).unwrap();
        assert_eq!(decision, want);
        assert_eq!(write.unwrap().starts_ns, at);
    }
    assert_eq!(guard.next_review(), Some(26));
    t.set(22);
    guard
        .forward(route(Role::Observer), q.key, &observe(4, 22))
        .unwrap();
    assert_eq!(
        guard.commit(None, Some((4, PASS))),
        Ok((Decision::Admit, None))
    );
    assert_eq!(guard.next_review(), None);
    assert_eq!(
        guard.commit(None, None),
        Err(GuardError::Monitor(MonitorError::ClosedTransition))
    );
    drop(guard);
    assert_eq!(ep.resource().status().phase, Phase::Running);
    assert_eq!(ep.resource().status().outcome, Outcome::Unknown);
    assert_eq!(
        ep.deliver(route(Role::Writer), q.key, &Event::Commit(3), || 22),
        Err(Error::NoCandidate)
    );
    assert!(d.barriers.is_empty());
    assert_eq!(d.writes.len(), 3);
}

#[test]
fn mismatch_or_existing_candidate_rejected_at_open() {
    let mut d = Device::default();
    let (mut ep, q) = open(&mut d);
    for changed in [
        Intent { pin: [0; 32], ..q },
        Intent {
            run: id("another"),
            ..q
        },
        Intent {
            clock: id("wall"),
            ..q
        },
        Intent {
            goal: id("another"),
            ..q
        },
        Intent {
            key: Key {
                generation: 8,
                ..q.key
            },
            ..q
        },
        Intent {
            window: Window { ttl_ns: 11, ..W },
            ..q
        },
        Intent {
            window: Window { tick_ns: 1, ..W },
            ..q
        },
        Intent {
            window: Window {
                deadline_ns: 121,
                ..W
            },
            ..q
        },
        Intent {
            window: Window { opened_ns: 11, ..W },
            ..q
        },
    ] {
        assert!(matches!(
            changed.bind(&mut ep, || 10),
            Err(GuardError::Incompatible)
        ));
    }
    ep.deliver(route(Role::Observer), q.key, &observe(1, 10), || 10)
        .unwrap();
    ep.deliver(
        route(Role::Provider),
        q.key,
        &Event::Propose(command(1)),
        || 10,
    )
    .unwrap();
    assert!(matches!(
        q.bind(&mut ep, || 10),
        Err(GuardError::Incompatible)
    ));
    assert_eq!(ep.resource().pending(), Some(&command(1)));
}

#[test]
fn one_nanosecond_can_cost_the_recovery_margin() {
    for final_at in [32, 33] {
        let mut d = Device::default();
        let (mut ep, q) = open(&mut d);
        let t = Cell::new(10);
        let mut g = q.bind(&mut ep, || t.get()).unwrap();
        for (n, at) in [(1, 20), (2, 28), (3, 32)] {
            t.set(at);
            g.forward(route(Role::Observer), q.key, &observe(n, at))
                .unwrap();
            if n < 3 {
                g.propose(Branch::Maintain, command(n)).unwrap();
                let (_, write) = g.commit(None, Some((n, PASS))).unwrap();
                assert!(write.is_some());
            } else {
                g.propose(Branch::Transfer, command(n)).unwrap();
            }
        }
        let reply = Reply {
            arrived_ns: 29,
            ..REPLY
        };
        assert_eq!(g.preview(Some(reply), Some((3, PASS))), Ok(Decision::Offer));
        t.set(final_at);
        let (decision, write) = g.commit(Some(reply), Some((3, PASS))).unwrap();
        if final_at == 32 {
            assert_eq!(decision, Decision::Offer);
            assert!(write.is_some());
        } else {
            assert_eq!(decision, Decision::Protect(Hazard::TransferLate));
            assert!(write.is_none());
            assert_eq!(g.status().cause, Cause::Vetoed);
        }
        drop(g);
        assert_eq!(d.writes.len(), if final_at == 32 { 3 } else { 2 });
    }
}

#[test]
fn revoked_or_asking_before_commit_cannot_reuse_the_consultation() {
    for event in [
        Event::Revoke,
        Event::Veto(true),
        Event::Reconnect(4),
        Event::Context(id("M13")),
        Event::Ask(Ask {
            request: 1,
            reason: id("help"),
            until_ns: 40,
        }),
    ] {
        let mut d = Device::default();
        let (mut ep, q) = open(&mut d);
        let t = Cell::new(10);
        let mut g = q.bind(&mut ep, || t.get()).unwrap();
        t.set(19);
        g.forward(route(Role::Observer), q.key, &observe(1, 18))
            .unwrap();
        g.propose(Branch::Transfer, command(1)).unwrap();
        g.forward(route(event.role()), q.key, &event).unwrap();
        assert_eq!(
            g.commit(Some(REPLY), Some((1, PASS))),
            Err(GuardError::Monitor(MonitorError::ClosedTransition))
        );
        drop(g);
        assert!(ep.resource().pending().is_none());
        if matches!(event, Event::Ask(_)) {
            let a = Advice {
                request: 1,
                context: id("M12"),
                goal: q.goal,
                hint: id("slow"),
            };
            ep.deliver(route(Role::Advisor), q.key, &Event::Advise(a), || 20)
                .unwrap();
            ep.deliver(route(Role::Observer), q.key, &observe(2, 21), || 21)
                .unwrap();
            ep.deliver(
                route(Role::Provider),
                q.key,
                &Event::Resume(Resume {
                    request: 1,
                    sample: 2,
                }),
                || 21,
            )
            .unwrap();
            assert_eq!(ep.resource().status().phase, Phase::Running);
            assert!(matches!(
                q.bind(&mut ep, || 21),
                Err(GuardError::Incompatible)
            ));
        }
        assert_eq!(d.barriers.len(), 1);
        assert!(d.writes.is_empty());
    }
}

#[test]
fn commit_checks_mode_sample_deadline_and_device() {
    for case in [
        "transfer_early",
        "keep_late",
        "new_frame",
        "lost",
        "device",
        "query",
        "expiry",
        "cancel",
    ] {
        let mut d = Device {
            reject: case == "device",
            ..Device::default()
        };
        let (mut ep, q) = open(&mut d);
        let t = Cell::new(10);
        let mut g = q.bind(&mut ep, || t.get()).unwrap();
        t.set(18);
        g.forward(route(Role::Observer), q.key, &observe(1, 18))
            .unwrap();
        let branch = if case == "keep_late" {
            Branch::Maintain
        } else {
            Branch::Transfer
        };
        g.propose(branch, command(1)).unwrap();
        t.set(19);
        let checked = Some((1, PASS));
        match case {
            "transfer_early" => assert_eq!(g.commit(None, checked), Err(GuardError::WrongBranch)),
            "keep_late" => assert_eq!(g.commit(Some(REPLY), checked), Err(GuardError::WrongBranch)),
            "new_frame" => {
                g.forward(route(Role::Observer), q.key, &observe(2, 19))
                    .unwrap();
                assert_eq!(g.commit(Some(REPLY), checked), Err(GuardError::WrongFrame));
            }
            "lost" => assert_eq!(
                g.commit(None, None),
                Ok((Decision::Protect(Hazard::Missing), None))
            ),
            "device" => assert_eq!(
                g.commit(Some(REPLY), checked),
                Err(GuardError::Base(Error::WriteFailed))
            ),
            "query" => assert_eq!(
                g.commit(
                    Some(Reply {
                        intent: [0; 32],
                        ..REPLY
                    }),
                    checked
                ),
                Err(GuardError::Monitor(MonitorError::WrongConsult))
            ),
            "expiry" => {
                t.set(W.deadline_ns);
                assert_eq!(
                    g.commit(Some(REPLY), checked),
                    Ok((Decision::Inactive, None))
                );
            }
            "cancel" => g.cancel().unwrap(),
            _ => unreachable!(),
        }
        drop(g);
        assert_eq!(ep.resource().status().phase, Phase::Retiring);
        assert_eq!(ep.resource().status().outcome, Outcome::Unknown);
        assert!(ep.resource().pending().is_none());
        assert_eq!(d.barriers.len(), 1);
        assert!(d.writes.is_empty());
    }
}

#[test]
fn watchdog_abandonment_and_clock_loss_cannot_leave_an_executable_candidate() {
    for at in [9, 19, 20, 21, MAX_TIME + 1] {
        let mut d = Device::default();
        let (mut ep, q) = open(&mut d);
        let t = Cell::new(10);
        let mut g = q.bind(&mut ep, || t.get()).unwrap();
        t.set(18);
        g.forward(route(Role::Observer), q.key, &observe(1, 18))
            .unwrap();
        g.propose(Branch::Maintain, command(1)).unwrap();
        t.set(at);
        match at {
            19 => (), // abrupt drop
            20 => assert_eq!(
                g.commit(None, None),
                Ok((Decision::Protect(Hazard::Missing), None))
            ),
            21 => assert_eq!(
                g.commit(None, None),
                Ok((Decision::Protect(Hazard::MonitorGap), None))
            ),
            _ => assert!(matches!(
                g.commit(None, None),
                Err(GuardError::BarrierFailed(_))
            )),
        }
        drop(g);
        let failed_clock = !(18..=MAX_TIME).contains(&at);
        assert_eq!(ep.draining(), failed_clock);
        assert!(ep.resource().pending().is_none());
        let expected = if failed_clock {
            Error::RetiredBinding
        } else {
            Error::WrongPhase
        };
        assert_eq!(
            ep.deliver(route(Role::Writer), q.key, &Event::Commit(1), || 22),
            Err(expected)
        );
        if failed_clock {
            ep.deliver(route(Role::Platform), q.key, &Event::Veto(true), || 23)
                .unwrap();
        }
        assert_eq!(ep.resource().status().phase, Phase::Retiring);
        assert!(d.writes.is_empty());
        assert_eq!(d.barriers.len(), 1);
    }
}

#[test]
fn first_transfer_write_is_still_supervised() {
    for case in ["abandon", "wait", "late", "revoke", "pending_on_admit"] {
        let mut d = Device::default();
        let (mut ep, mut q) = open(&mut d);
        q.window.transfer_ns = 12;
        let t = Cell::new(10);
        let mut g = q.bind(&mut ep, || t.get()).unwrap();
        t.set(18);
        g.forward(route(Role::Observer), q.key, &observe(1, 18))
            .unwrap();
        g.propose(Branch::Transfer, command(1)).unwrap();
        let (decision, w) = g.commit(Some(REPLY), Some((1, PASS))).unwrap();
        assert_eq!(decision, Decision::Offer);
        assert!(w.is_some());
        assert_eq!(g.next_review(), Some(28));
        t.set(20);
        g.forward(route(Role::Observer), q.key, &observe(2, 20))
            .unwrap();
        if case == "revoke" {
            g.forward(route(Role::Issuer), q.key, &Event::Revoke)
                .unwrap();
        } else if case != "abandon" {
            g.propose(Branch::Transfer, command(2)).unwrap();
            if case == "pending_on_admit" {
                assert_eq!(
                    g.commit(None, Some((2, PASS))),
                    Err(GuardError::WrongBranch)
                );
            } else {
                let findings = Findings {
                    release: Grade::Unknown,
                    ..PASS
                };
                let (d, write) = g.commit(None, Some((2, findings))).unwrap();
                assert_eq!(d, Decision::Advance(transition::Await::Release));
                assert!(write.is_some());
                assert_eq!(g.next_review(), Some(30));
                t.set(30);
                g.forward(route(Role::Observer), q.key, &observe(3, 30))
                    .unwrap();
                let result = if case == "late" {
                    g.commit(None, Some((3, findings))).unwrap()
                } else {
                    g.commit(None, Some((3, PASS))).unwrap()
                };
                let want = if case == "late" {
                    Decision::Protect(Hazard::TransferTimeout)
                } else {
                    Decision::Admit
                };
                assert_eq!(result, (want, None));
            }
        }
        drop(g);
        assert!(ep.resource().pending().is_none());
        assert_eq!(ep.resource().status().outcome, Outcome::Unknown);
        assert_eq!(
            ep.resource().status().phase == Phase::Running,
            case == "wait"
        );
        assert_eq!(d.barriers.len(), usize::from(case != "wait"));
    }
}

#[test]
fn hashing_time_consumes_the_original_local_review_budget() {
    let mut d = Device::default();
    let (mut ep, q) = open(&mut d);
    let t = Cell::new(15);
    let mut g = q.bind(&mut ep, || t.get()).unwrap();
    assert_eq!(g.next_review(), Some(20));
    t.set(21);
    assert_eq!(
        g.commit(None, None),
        Ok((Decision::Protect(Hazard::MonitorGap), None))
    );
    drop(g);
    let (mut ep, q) = open(&mut d);
    assert!(matches!(
        q.bind(&mut ep, || 21),
        Err(GuardError::Incompatible)
    ));
    let (mut ep, q) = open(&mut d);
    ep.deliver(route(Role::Observer), q.key, &observe(1, 11), || 11)
        .unwrap();
    assert!(matches!(
        q.bind(&mut ep, || 12),
        Err(GuardError::Incompatible)
    ));
}
