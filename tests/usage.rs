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
    #[cfg(not(test))]
    c3::cancel_exact_candidate_once();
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

// Standalone builds include this file from tools/freestanding.rs, which provides common.
#[cfg(test)]
mod common;

mod c3 {
    #[cfg(test)]
    use crate::common::setup;
    use crate::common::{dimensions, id};
    use weftlark::*;

    #[derive(Default)]
    struct Sink {
        write: Option<(Key, u32)>,
        barrier: Option<Cause>,
    }

    impl<S: Storage> Platform<S> for Sink {
        fn try_write(&mut self, w: Write<S>) -> bool {
            assert!(self.write.replace((w.key, w.seq)).is_none());
            true
        }
        fn barrier(&mut self, _: Key, _: u64, _: Phase, cause: Cause) {
            assert!(self.barrier.replace(cause).is_none());
        }
    }

    fn open<S: Storage>(profile: Profile<S>, sink: &mut Sink) -> Endpoint<&mut Sink, (), S> {
        Installation {
            binding_id: [1; 32],
            release_id: [2; 32],
            scope: Scope::new(World::Simulation, id("trial")).unwrap(),
            profile,
        }
        .open(sink)
        .unwrap()
    }

    fn route(binding_id: Digest, by: Role) -> Route {
        let source = match by {
            Role::Observer => Source::Measurement,
            Role::Device => Source::Receipt,
            Role::Verifier => Source::Assessment,
            _ => Source::Local,
        };
        Route {
            binding_id,
            origin: Origin {
                world: World::Simulation,
                run: id("trial"),
                source,
            },
            by,
        }
    }

    fn send<S: Storage>(
        e: &mut Endpoint<&mut Sink, (), S>,
        k: Key,
        at: u64,
        event: Event<S>,
    ) -> Check<Option<Write<S>>> {
        e.deliver(route(e.binding_id(), event.role()), k, &event, || at)
    }

    fn stamp<S: Storage>(p: &Profile<S>, sampled_ns: u64, error_ns: u64) -> Stamp {
        Stamp {
            clock: p.clock,
            context: p.context,
            sampled_ns,
            error_ns,
        }
    }

    fn sample<S: Storage>(stamp: Stamp, sample: u32) -> Event<S> {
        Event::Observe(Observe {
            stamp,
            sample,
            clear: true,
            values: S::Inputs::from_slice(&[0]).unwrap(),
        })
    }

    fn propose<S: Storage>(seq: u32, sample: u32, expires_ns: u64) -> Event<S> {
        Event::Propose(Proposal {
            seq,
            sample,
            expires_ns,
            values: S::Array::from_slice(&[1]).unwrap(),
        })
    }

    #[test]
    fn pending_time_is_original_evidence_even_when_the_sample_is_stale() {
        let (p, k, g) = setup("arm");
        let mut sink = Sink::default();
        let mut e = open(p, &mut sink);
        assert_eq!(e.resource().pending_window(), None);
        send(&mut e, k, 10, Event::Delegate(g)).unwrap();
        send(&mut e, k, 16, sample(stamp(&p, 14, 2), 1)).unwrap();
        assert_eq!(e.resource().pending_window(), None);
        send(&mut e, k, 17, propose(1, 1, 60)).unwrap();
        let initial = PendingWindow {
            accepted_ns: 10,
            deadline_ns: 120,
            sample_until_ns: 22, // 14 - 2 + 10, independent of arrival and proposal times.
        };
        assert_eq!(e.resource().pending_window(), Some(initial));
        assert_eq!(e.resource().pending().unwrap().expires_ns, 60);
        // The 2 ns action would end at exactly 22 ns. A failed commit cannot extend it.
        assert_eq!(
            send(&mut e, k, 20, Event::Commit(1)),
            Err(Error::StaleSample)
        );
        e.tick(22).unwrap();
        assert_eq!(e.resource().pending_window(), Some(initial));
        assert_eq!(e.resource().last_time(), 22);
        send(&mut e, k, 23, sample(stamp(&p, 22, 1), 2)).unwrap();
        assert_eq!(e.resource().pending_window(), None);
        send(&mut e, k, 24, propose(2, 2, 29)).unwrap();
        assert_eq!(
            e.resource().pending_window(),
            Some(PendingWindow {
                sample_until_ns: 31,
                ..initial
            })
        );
        assert!(!e.cancel_candidate(k, 1));
        assert!(send(&mut e, k, 26, Event::Commit(2)).unwrap().is_some());
        assert_eq!(e.resource().pending_window(), None);
        assert!(!e.cancel_candidate(k, 2));
        assert_eq!(sink.write, Some((k, 2)));
        assert!(sink.barrier.is_none());
    }

    #[test]
    fn raw_sample_horizon_can_exceed_the_clock_but_never_extend_a_grant() {
        let (mut p, k, mut g) = setup("arm");
        p.ttl_ns = MAX_TIME;
        g.deadline_ns = MAX_TIME;
        let mut sink = Sink::default();
        let mut e = open(p, &mut sink);
        send(&mut e, k, MAX_TIME - 20, Event::Delegate(g)).unwrap();
        send(
            &mut e,
            k,
            MAX_TIME - 10,
            sample(stamp(&p, MAX_TIME - 12, 2), 1),
        )
        .unwrap();
        send(&mut e, k, MAX_TIME - 9, propose(1, 1, MAX_TIME)).unwrap();
        let info = e.resource().pending_window().unwrap();
        assert_eq!(info.sample_until_ns, u64::MAX - 15);
        assert_eq!(info.deadline_ns, MAX_TIME);
        assert_eq!(
            send(&mut e, k, MAX_TIME - 2, Event::Commit(1)),
            Err(Error::InvalidWindow)
        );
        e.tick(MAX_TIME).unwrap();
        assert_eq!(e.resource().pending_window(), None);
        assert!(!e.cancel_candidate(k, 1));
        assert!(sink.write.is_none());
        assert_eq!(sink.barrier, Some(Cause::Expired));
    }

    // Also run in the allocator-free probe.
    #[cfg_attr(test, test)]
    #[inline(never)]
    pub(super) fn cancel_exact_candidate_once() {
        let (p, k, g) = dimensions::<Inline<1, 1>>(id("arm"), 1, 1).unwrap();
        let mut sink = Sink::default();
        let mut e = open(p, &mut sink);
        send(&mut e, k, 1, Event::Delegate(g)).unwrap();
        send(&mut e, k, 2, sample(stamp(&p, 2, 0), 1)).unwrap();
        send(&mut e, k, 3, propose(1, 1, 80)).unwrap();
        send(&mut e, k, 4, propose(2, 1, 90)).unwrap();
        let before = e.resource().status();
        for wrong in [
            Key {
                resource: id("base"),
                ..k
            },
            Key {
                task: id("T2"),
                ..k
            },
            Key {
                generation: k.generation + 1,
                ..k
            },
        ] {
            assert!(!e.cancel_candidate(wrong, 2));
        }
        for seq in [0, 1, 3] {
            assert!(!e.cancel_candidate(k, seq));
        }
        assert_eq!(e.resource().pending().unwrap().seq, 2);
        assert_eq!(e.resource().pending_window().unwrap().sample_until_ns, 12);
        assert!(e.cancel_candidate(k, 2));
        assert!(!e.cancel_candidate(k, 2));
        assert_eq!(e.resource().pending_window(), None);
        assert_eq!(e.resource().status(), before);
        assert_eq!(e.resource().last_time(), 4);
        assert_eq!(
            send(&mut e, k, 5, Event::Commit(2)),
            Err(Error::NoCandidate)
        );
        assert_eq!(
            send(&mut e, k, 5, propose(2, 1, 90)),
            Err(Error::SequenceOrder)
        );
        send(&mut e, k, 6, propose(3, 1, 90)).unwrap();
        assert!(!e.cancel_candidate(k, 2));
        assert!(send(&mut e, k, 7, Event::Commit(3)).unwrap().is_some());
        // Cancel a successor during the previous write's action interval.
        send(&mut e, k, 7, propose(4, 1, 90)).unwrap();
        assert_eq!(send(&mut e, k, 8, Event::Commit(4)), Err(Error::Overlap));
        assert!(e.cancel_candidate(k, 4));
        send(&mut e, k, 8, Event::Ack(3)).unwrap();
        assert_eq!(sink.write, Some((k, 3)));
        assert!(sink.barrier.is_none());
    }

    #[test]
    fn late_cancellation_cannot_discard_the_next_generations_first_proposal() {
        let (p, old, g) = setup("arm");
        let mut sink = Sink::default();
        let mut e = open(p, &mut sink);
        send(&mut e, old, 1, Event::Delegate(g)).unwrap();
        send(&mut e, old, 2, sample(stamp(&p, 2, 0), 1)).unwrap();
        send(&mut e, old, 3, propose(1, 1, 80)).unwrap();
        send(&mut e, old, 4, Event::Revoke).unwrap();
        assert_eq!(e.resource().pending_window(), None);
        let exit = Effect {
            stamp: stamp(&p, 5, 0),
            proof: 1,
            exited: true,
        };
        send(&mut e, old, 5, Event::Effect(exit)).unwrap();
        send(&mut e, old, 5, Event::Exit(1)).unwrap();
        let new = Key {
            generation: old.generation + 1,
            ..old
        };
        send(&mut e, new, 6, Event::Delegate(g)).unwrap();
        send(&mut e, new, 7, sample(stamp(&p, 7, 0), 1)).unwrap();
        send(&mut e, new, 8, propose(1, 1, 80)).unwrap();
        assert!(!e.cancel_candidate(old, 1));
        assert_eq!(e.resource().pending_window().unwrap().accepted_ns, 6);
        assert!(send(&mut e, new, 9, Event::Commit(1)).unwrap().is_some());
        assert_eq!(sink.write, Some((new, 1)));
        assert_eq!(sink.barrier, Some(Cause::Revoked));
    }

    #[test]
    fn additional_occupancy_can_only_delay_the_next_dispatch() {
        let (p, k, g) = setup("arm");
        let mut sink = Sink::default();
        let mut e = open(p, &mut sink);
        send(&mut e, k, 1, Event::Delegate(g)).unwrap();
        send(&mut e, k, 2, sample(stamp(&p, 2, 0), 1)).unwrap();
        send(&mut e, k, 3, propose(1, 1, 80)).unwrap();
        let writer = route(e.binding_id(), Role::Writer);
        assert_eq!(
            e.deliver_after(writer, k, &Event::Commit(1), 7, || 6),
            Err(Error::Overlap)
        );
        assert_eq!(e.resource().last_time(), 6);
        let w = e
            .deliver_after(writer, k, &Event::Commit(1), 7, || 7)
            .unwrap()
            .unwrap();
        assert_eq!((w.starts_ns, w.ends_ns), (7, 9));
        send(&mut e, k, 7, propose(2, 1, 80)).unwrap();
        // A shorter bound must not erase the local end of the first command.
        for end in [0, 7, 8] {
            assert_eq!(
                e.deliver_after(writer, k, &Event::Commit(2), end, || 8),
                Err(Error::Overlap)
            );
        }
        assert_eq!(e.resource().pending().unwrap().seq, 2);
        assert_eq!(sink.write, Some((k, 1)));
    }

    #[test]
    fn final_evidence_waits_for_occupancy_but_a_violation_can_be_recorded_early() {
        for (end, sampled, uncertainty, early) in [
            (0, 5, 0, true), // The local action lasts to 6 ns.
            (0, 6, 0, false),
            (7, 7, 1, true),
            (7, 7, 0, false),
            (12, 8, 0, true), // Even the arrival at 9 ns precedes the supplied end.
        ] {
            let (p, k, g) = setup("arm");
            let mut sink = Sink::default();
            let mut e = open(p, &mut sink);
            send(&mut e, k, 1, Event::Delegate(g)).unwrap();
            send(&mut e, k, 2, sample(stamp(&p, 2, 0), 1)).unwrap();
            send(&mut e, k, 3, propose(1, 1, 80)).unwrap();
            send(&mut e, k, 4, Event::Commit(1)).unwrap();
            let mut deliver = |event: Event, at| {
                e.deliver_after(route(e.binding_id(), event.role()), k, &event, end, || at)
            };
            deliver(Event::Finish, 4).unwrap();
            let proof = Effect {
                stamp: stamp(&p, sampled, uncertainty),
                proof: 1,
                exited: true,
            };
            deliver(Event::Effect(proof), 9).unwrap();
            let assessment = Assessment {
                proof: 1,
                criterion: p.skill.criterion,
                goal: g.goal,
                target: Grade::Pass,
                constraints: Grade::Pass,
                history: Grade::Pass,
            };
            let expected = if early {
                Err(Error::EarlyProof)
            } else {
                Ok(None)
            };
            assert_eq!(deliver(Event::Verify(assessment), 9), expected);
            assert_eq!(deliver(Event::Exit(1), 9), expected);
            let expected_status = if early {
                deliver(Event::Violation(1), 9).unwrap();
                (Phase::Retiring, Outcome::Failure)
            } else {
                (Phase::Closed, Outcome::Success)
            };
            let status = e.resource().status();
            assert_eq!((status.phase, status.outcome), expected_status);
            assert_eq!(sink.barrier, Some(Cause::Finished));
        }
    }
}
