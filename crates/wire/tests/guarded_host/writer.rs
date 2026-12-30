//! Exercise the guarded route through a real C3 Endpoint and an in-memory sink.
#[path = "writer/late.rs"]
mod late;
#[path = "writer/reports.rs"]
mod reports;
#[path = "writer/unwind.rs"]
mod unwind;

use super::{
    Host, Lease, UPSTREAM, cell, check, classify, evidence, fact, hex, manifest_id, written,
};
use serde_json::{Value, json};
use weftlark::usage::{Actual, Decision};
use weftlark::*;
use weftlark_wire::{
    Names,
    membership::{GuardedWriter, PreparedUse, Refusal, WriteAttempt, WriterError},
};

const ACTION: [i32; 2] = [7, -11];

#[derive(Default)]
struct Device {
    refuse: bool,
    calls: usize,
    writes: Vec<Write>,
    barriers: Vec<Cause>,
}

impl Platform for Device {
    fn try_write(&mut self, write: Write) -> bool {
        self.calls += 1;
        if self.refuse {
            return false;
        }
        self.writes.push(write);
        true
    }

    fn barrier(&mut self, _: Key, _: u64, _: Phase, cause: Cause) {
        self.barriers.push(cause);
    }
}

fn id(value: &str) -> Id {
    Id::new(value).unwrap()
}

fn key() -> Key {
    Key {
        resource: id("hand.left"),
        task: id("grip"),
        generation: 7,
    }
}

fn route(by: Role) -> Route {
    Route {
        binding_id: [1; 32],
        origin: Origin {
            world: World::Simulation,
            run: id("demo"),
            source: match by {
                Role::Observer => Source::Measurement,
                Role::Verifier => Source::Assessment,
                _ => Source::Local,
            },
        },
        by,
    }
}

fn installation(ttl_ns: u64) -> Installation {
    let axis = |name| Axis {
        name: id(name),
        unit: id("um"),
        min: -50,
        max: 50,
        max_step: 20,
        initial: 0,
    };
    Installation {
        release_id: [2; 32],
        binding_id: [1; 32],
        scope: Scope::new(World::Simulation, id("demo")).unwrap(),
        profile: Profile {
            resource: key().resource,
            profile: id("hand.1"),
            clock: id("sim"),
            frame: id("bench"),
            context: id("lab"),
            epoch: 2,
            floor: 6,
            skill: Skill {
                name: id("grip"),
                revision: id("1"),
                mode: id("position"),
                criterion: id("held"),
            },
            tick_ns: 3,
            ttl_ns,
            axes: Axes::from_slice(&[axis("first"), axis("second")]).unwrap(),
            inputs: Axes::from_slice(&[Signal {
                name: id("gap"),
                unit: id("um"),
            }])
            .unwrap(),
        },
    }
}

fn observe(sample: u32, at: u64) -> Event {
    Event::Observe(Observe {
        sample,
        stamp: Stamp {
            clock: id("sim"),
            context: id("lab"),
            sampled_ns: at,
            error_ns: 0,
        },
        clear: true,
        values: Values::from_slice(&[5]).unwrap(),
    })
}

fn propose(seq: u32) -> Event {
    Event::Propose(Proposal {
        seq,
        sample: 1,
        expires_ns: 190,
        values: Values::from_slice(&ACTION).unwrap(),
    })
}

fn receipt(pin: Digest, at: u64) -> Option<Actual> {
    Some(Actual {
        at_ns: Some(at),
        ..written(pin).unwrap()
    })
}

fn effect(proof: u32, sampled_ns: u64, error_ns: u64) -> Event {
    Event::Effect(Effect {
        stamp: Stamp {
            clock: id("sim"),
            context: id("lab"),
            sampled_ns,
            error_ns,
        },
        proof,
        exited: true,
    })
}

fn verify(proof: u32) -> Event {
    Event::Verify(Assessment {
        proof,
        criterion: id("held"),
        goal: id("grasp"),
        target: Grade::Pass,
        constraints: Grade::Pass,
        history: Grade::Pass,
    })
}

struct Bench {
    host: Host<Value>,
    lease: Lease<u32>,
    intent: Value,
}

impl Bench {
    fn new() -> Self {
        let (host, lease, mut intent) = cell(190);
        intent["action"] = json!(hex(&manifest_id(&json!(ACTION))));
        Self {
            host,
            lease,
            intent,
        }
    }

    fn pin(&self) -> Digest {
        manifest_id(&self.intent)
    }

    fn prepare(&self) -> PreparedUse {
        self.host
            .prepare_use(&self.lease, self.pin(), &self.intent, classify)
            .unwrap()
    }

    fn writer<'a, P: Platform>(
        &mut self,
        sink: &'a mut P,
        ttl: u64,
    ) -> GuardedWriter<&'a mut P, (), Inline> {
        let i = installation(ttl);
        let grant = Event::Delegate(Grant {
            profile: i.profile.profile,
            epoch: i.profile.epoch,
            context: i.profile.context,
            skill: i.profile.skill,
            goal: id("grasp"),
            deadline_ns: 200,
            lower: Values::from_slice(&[-20; 2]).unwrap(),
            upper: Values::from_slice(&[20; 2]).unwrap(),
        });
        let ep = i.open(sink).unwrap();
        let mut writer = self.host.writer("kit", 1, ep, Names::default()).unwrap();
        for event in [grant, observe(1, 100), propose(3)] {
            writer
                .deliver(route(event.role()), key(), &event, || 100)
                .unwrap();
        }
        writer
    }

    fn commit(
        &self,
        attempt: &mut WriteAttempt<'_, &mut Device, (), Inline>,
        d: u64,
    ) -> Result<(Decision, Option<Write>), WriterError> {
        let now = self.host.now();
        let pin = self.pin();
        attempt.commit(
            &self.host,
            &self.lease,
            check(pin, now),
            evidence(pin, now),
            fact,
            || d,
        )
    }
}

#[test]
fn writer_requires_the_current_member_and_matching_endpoint_scope() {
    let mut bench = Bench::new();
    for (member, incarnation) in [("absent", 1), ("kit", 2)] {
        let ep = installation(90).open(Device::default()).unwrap();
        assert_eq!(
            bench
                .host
                .writer(member, incarnation, ep, Names::default())
                .err(),
            Some(Refusal::Changed)
        );
    }
    let mut wrong_world = installation(90);
    wrong_world.scope = Scope::new(World::Physical, id("demo")).unwrap();
    let mut wrong_run = installation(90);
    wrong_run.scope = Scope::new(World::Simulation, id("other")).unwrap();
    let mut wrong_clock = installation(90);
    wrong_clock.profile.clock = id("other");
    let mut unresolved = installation(90);
    unresolved.profile.clock = Id::handle(17);
    let mut unresolved_resource = installation(90);
    unresolved_resource.profile.resource = Id::handle(18);
    for i in [
        wrong_world,
        wrong_run,
        wrong_clock,
        unresolved,
        unresolved_resource,
    ] {
        let ep = i.open(Device::default()).unwrap();
        assert_eq!(
            bench.host.writer("kit", 1, ep, Names::default()).err(),
            Some(Refusal::Changed)
        );
    }
}

#[test]
fn an_installed_resource_cannot_be_reopened_within_the_same_incarnation() {
    let mut bench = Bench::new();
    let endpoint = || installation(90).open(Device::default()).unwrap();
    let first = bench
        .host
        .writer("kit", 1, endpoint(), Names::default())
        .unwrap();
    let mut other = installation(90);
    other.profile.resource = id("hand.right");
    let right = other.open(Device::default()).unwrap();
    assert!(bench.host.writer("kit", 1, right, Names::default()).is_ok());
    assert_eq!(
        bench
            .host
            .writer("kit", 1, endpoint(), Names::default())
            .err(),
        Some(Refusal::Collision)
    );
    drop(first);
    assert_eq!(
        bench
            .host
            .writer("kit", 1, endpoint(), Names::default())
            .err(),
        Some(Refusal::Collision)
    );
    let change = bench.host.control(&json!({
        "scope":bench.host.scope_id(), "op":"leave", "at_ns":"101", "member":"kit", "incarnation":1
    })).unwrap();
    assert!(change.retired.contains("grip"));
    assert_eq!(
        bench
            .host
            .join("kit", 2, 200, super::kit(&super::catalog()))
            .unwrap()
            .code,
        "ok"
    );
    assert_eq!(
        bench
            .host
            .writer("kit", 1, endpoint(), Names::default())
            .err(),
        Some(Refusal::Changed)
    );
    assert!(
        bench
            .host
            .writer("kit", 2, endpoint(), Names::default())
            .is_ok()
    );
    assert_eq!(bench.host.owner_of("hand.left"), Some("grip"));
}

#[test]
fn foreign_or_unpolled_time_cannot_expire_the_grant() {
    for foreign in [true, false] {
        let mut bench = Bench::new();
        let mut other = Bench::new();
        assert_eq!(bench.pin(), other.pin());
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        assert_eq!(
            writer.start(&mut other.prepare()).err(),
            Some(WriterError::Changed)
        );
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        other.host.tick(200).unwrap();
        let source = if foreign { &other } else { &bench };
        let failed = attempt.commit(
            &source.host,
            &source.lease,
            check(bench.pin(), 200),
            |_| None,
            fact,
            || panic!("untrusted clock"),
        );
        let reason = if foreign {
            Refusal::Changed
        } else {
            Refusal::Clock
        };
        assert_eq!(failed.err(), Some(WriterError::Host(reason)));
        drop(attempt);
        writer
            .deliver(route(Role::Provider), key(), &propose(4), || 101)
            .unwrap();
        assert_eq!(writer.endpoint().resource().status().phase, Phase::Running);
        assert_eq!(device.calls, 0);
        assert!(device.barriers.is_empty());
    }
}

#[test]
fn approval_cannot_substitute_for_the_exact_pending_candidate() {
    let mut bench = Bench::new();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let original = bench.intent.clone();
    for (field, replacement) in [
        ("pin", json!(hex(&[9; 32]))),
        ("resource", json!("hand.right")),
        ("generation", json!(8)),
        ("seq", json!(4)),
        ("epoch", json!(3)),
        ("accepted_ns", json!("99")),
        ("expires_ns", json!("189")),
        ("deadline_ns", json!("199")),
        ("tick_ns", json!("4")),
        ("action", json!(hex(&manifest_id(&json!([-11, 7]))))),
        ("action", json!(hex(&manifest_id(&json!([7]))))),
    ] {
        bench.intent = original.clone();
        bench.intent[field] = replacement;
        if field == "accepted_ns" {
            bench.intent["guards"]["authority"]["since_ns"] = json!("99");
        }
        let mut prep = bench.prepare();
        assert_eq!(
            writer.start(&mut prep).err(),
            Some(WriterError::Changed),
            "{field}"
        );
        assert_eq!(writer.endpoint().resource().pending().unwrap().seq, 3);
    }
    bench.intent = original;
    let mut prep = bench.prepare();
    drop(writer.start(&mut prep).unwrap());
    assert!(writer.endpoint().resource().pending().is_none());
    assert_eq!(
        writer.start(&mut bench.prepare()).err(),
        Some(WriterError::Changed)
    );
    assert_eq!(device.calls, 0);
}

#[test]
fn only_guarded_commit_can_dispatch_and_each_candidate_writes_once() {
    for d in [100, 114] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let direct = Event::Commit(3);
        let never = || panic!("a reserved event cannot reach the clock");
        assert_eq!(
            writer.deliver(route(Role::Writer), key(), &direct, never),
            Err(WriterError::ReservedCommit)
        );
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        assert_eq!(
            attempt.deliver(route(Role::Writer), key(), &direct, never),
            Err(WriterError::ReservedCommit)
        );
        let (decision, write) = bench.commit(&mut attempt, d).unwrap();
        assert_eq!(decision.reason, "ok");
        let write = write.unwrap();
        assert_eq!(
            (write.key, write.seq, write.starts_ns, write.ends_ns),
            (key(), 3, d, d + 3)
        );
        assert_eq!(write.values.as_slice(), ACTION);
        assert_eq!(
            attempt.record(written(bench.pin())).unwrap().reason,
            "confirmed"
        );
        bench.host.tick(120).unwrap();
        let pin = bench.pin();
        let watch = attempt
            .watch(
                &bench.host,
                &bench.lease,
                check(pin, 120),
                evidence(pin, 120),
                fact,
            )
            .unwrap();
        assert_eq!(watch.reason, "ok");
        assert!(matches!(
            bench.commit(&mut attempt, 120),
            Err(WriterError::Changed)
                | Ok((
                    Decision {
                        reason: "inactive",
                        ..
                    },
                    None
                ))
        ));
        drop(attempt);
        assert!(writer.endpoint().resource().pending().is_none());
        assert_eq!(device.writes, [write]);
        assert_eq!(device.calls, 1);
    }
}

#[test]
fn coverage_refusal_cannot_read_dispatch_time_or_reuse_the_candidate() {
    let mut bench = Bench::new();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let mut prep = bench.prepare();
    let mut attempt = writer.start(&mut prep).unwrap();
    let pin = bench.pin();
    bench.host.tick(120).unwrap();
    let (decision, write) = attempt
        .commit(
            &bench.host,
            &bench.lease,
            check(pin, 120),
            |name| evidence(pin, 120)(name).filter(|_| name != UPSTREAM),
            fact,
            || panic!("missing upstream was dispatched"),
        )
        .unwrap();
    assert_eq!((decision.reason, write), ("guard_missing", None));
    assert!(attempt.endpoint().resource().pending().is_none());
    drop(attempt);
    assert_eq!(
        writer.deliver(route(Role::Provider), key(), &propose(4), || 119),
        Err(WriterError::Base(Error::ClockRegression))
    );
    assert_eq!(
        writer.start(&mut bench.prepare()).err(),
        Some(WriterError::Changed)
    );
    assert_eq!(device.calls, 0);
}

#[test]
fn an_expired_membership_with_no_monitor_proof_still_ticks_the_grant() {
    let mut bench = Bench::new();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let mut prep = bench.prepare();
    let mut attempt = writer.start(&mut prep).unwrap();
    assert!(bench.host.tick(200).unwrap().retired.contains("grip"));
    let result = attempt.commit(
        &bench.host,
        &bench.lease,
        check(bench.pin(), 200),
        |_| None,
        fact,
        || panic!("expired grant was dispatched"),
    );
    assert!(result.is_err());
    let status = attempt.endpoint().resource().status();
    assert_eq!(
        (status.phase, status.cause),
        (Phase::Retiring, Cause::Expired)
    );
    drop(attempt);
    assert_eq!(device.barriers, [Cause::Expired]);
    assert_eq!(device.calls, 0);
}

#[test]
fn dispatch_must_fit_the_closed_interval_and_the_sample_must_cover_the_full_tick() {
    for (d, ttl, expected) in [
        (99, 90, Some(WriterError::OutsideBound)),
        (115, 90, Some(WriterError::OutsideBound)),
        // At d = 100 the sample could cover the local tick until 103.
        // The full worst-case interval ends at U + tick = 117.
        (100, 17, Some(WriterError::Base(Error::StaleSample))),
        (100, 18, None),
    ] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, ttl);
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        let result = bench.commit(&mut attempt, d);
        let expected_calls = usize::from(expected.is_none());
        assert_eq!(result.err(), expected, "d {d} ttl {ttl}");
        assert!(attempt.endpoint().resource().pending().is_none());
        drop(attempt);
        assert_eq!(device.calls, expected_calls);
    }
}

#[test]
fn a_newer_candidate_survives_an_old_attempt_being_dropped_or_refused() {
    for try_old in [false, true] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut original = bench.prepare();
        let mut old = writer.start(&mut original).unwrap();
        old.deliver(route(Role::Provider), key(), &propose(4), || 100)
            .unwrap();
        if try_old {
            assert_eq!(
                bench.commit(&mut old, 100).err(),
                Some(WriterError::Changed)
            );
        }
        drop(old);
        assert_eq!(writer.endpoint().resource().pending().unwrap().seq, 4);
        assert_eq!(
            writer.start(&mut bench.prepare()).err(),
            Some(WriterError::Changed)
        );
        bench.intent["seq"] = json!(4);
        let mut current = bench.prepare();
        let mut next = writer.start(&mut current).unwrap();
        assert_eq!(bench.commit(&mut next, 100).unwrap().1.unwrap().seq, 4);
        drop(next);
        assert_eq!(device.calls, 1);
        assert_eq!(device.writes[0].seq, 4);
    }
}

#[test]
fn current_guard_evidence_cannot_restore_a_cancelled_c3_candidate() {
    for event in [
        observe(2, 101),
        Event::Revoke,
        Event::Veto(true),
        Event::Reconnect(3),
    ] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        let target = if event.resource_only() {
            Key::resource_only(key().resource)
        } else {
            key()
        };
        attempt
            .deliver(route(event.role()), target, &event, || 101)
            .unwrap();
        bench.host.tick(101).unwrap();
        assert_eq!(
            bench.commit(&mut attempt, 101).err(),
            Some(WriterError::Changed)
        );
        assert!(attempt.endpoint().resource().pending().is_none());
        drop(attempt);
        assert_eq!(device.calls, 0);
    }
}

#[test]
fn membership_loss_or_platform_refusal_cannot_leave_a_reusable_proposal() {
    for member_lost in [true, false] {
        let mut bench = Bench::new();
        let mut device = Device {
            refuse: true,
            ..Device::default()
        };
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        let expected = if member_lost {
            bench.host.control(&json!({
                "scope":bench.host.scope_id(), "op":"leave", "at_ns":"101", "member":"camera","incarnation":4
            })).unwrap();
            WriterError::Host(Refusal::Membership("retiring"))
        } else {
            WriterError::Base(Error::WriteFailed)
        };
        assert_eq!(bench.commit(&mut attempt, 102).err(), Some(expected));
        assert!(attempt.endpoint().resource().pending().is_none());
        drop(attempt);
        assert_eq!(device.calls, usize::from(!member_lost));
        assert!(device.writes.is_empty());
        if !member_lost {
            assert_eq!(device.barriers, [Cause::WriteFailed]);
        }
        assert_eq!(bench.host.owner_of("hand.left"), Some("grip"));
    }
}

#[test]
fn missing_or_predispatch_receipts_do_not_start_supervision() {
    for early in [true, false] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        let pin = bench.pin();
        assert!(bench.commit(&mut attempt, 114).unwrap().1.is_some());
        if early {
            assert_eq!(
                attempt.record(receipt(pin, 113)),
                Err(WriterError::WrittenBeforeDispatch)
            );
        } else {
            let report = attempt.record(None).unwrap();
            assert_eq!((report.state, report.reason), ("unknown", "unobserved"));
        }
        bench.host.tick(120).unwrap();
        let result = attempt.watch(
            &bench.host,
            &bench.lease,
            check(pin, 120),
            evidence(pin, 120),
            fact,
        );
        assert!(matches!(
            result,
            Err(WriterError::Changed)
                | Ok(Decision {
                    reason: "inactive",
                    ..
                })
        ));
        drop(attempt);
        assert_eq!(device.calls, 1);
    }
}

#[test]
fn a_late_dispatch_clock_observation_still_advances_c3() {
    for d in [115, 200] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        assert_eq!(
            bench.commit(&mut attempt, d).err(),
            Some(WriterError::OutsideBound)
        );
        drop(attempt);
        assert_eq!(
            writer.deliver(route(Role::Provider), key(), &propose(4), || d - 1),
            Err(WriterError::Base(Error::ClockRegression))
        );
        let status = writer.endpoint().resource().status();
        if d == 200 {
            assert_eq!(
                (status.phase, status.cause),
                (Phase::Retiring, Cause::Expired)
            );
            assert_eq!(device.barriers, [Cause::Expired]);
        } else {
            assert_eq!(status.phase, Phase::Running);
        }
        assert_eq!(device.calls, 0);
    }
}

#[test]
fn delayed_evidence_is_compared_with_the_first_revocation_barrier() {
    for w in [103, 104, 105, 106] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        let pin = bench.pin();
        assert!(bench.commit(&mut attempt, 100).unwrap().1.is_some());
        attempt
            .deliver(route(Role::Issuer), key(), &Event::Revoke, || 105)
            .unwrap();
        // A later platform veto cannot move the observed loss forward.
        attempt
            .deliver(
                route(Role::Platform),
                Key::resource_only(key().resource),
                &Event::Veto(true),
                || 107,
            )
            .unwrap();
        let result = attempt.record(receipt(pin, w));
        if w < 105 {
            let report = result.unwrap();
            assert_eq!((report.state, report.reason), ("written", "confirmed"));
        } else {
            assert_eq!(result, Err(WriterError::WrittenAtOrAfterBarrier));
        }
        bench.host.tick(108).unwrap();
        assert_eq!(
            attempt.watch(
                &bench.host,
                &bench.lease,
                check(pin, 108),
                evidence(pin, 108),
                fact
            ),
            Err(WriterError::Changed)
        );
        drop(attempt);
        assert_eq!(device.calls, 1);
        assert_eq!(bench.host.owner_of("hand.left"), Some("grip"));
    }
}

#[test]
fn abandoning_a_dispatch_or_losing_supervision_blocks_the_next_candidate() {
    #[derive(Debug)]
    enum Loss {
        Dropped,
        Missing,
        Early,
        Uncovered,
    }
    for loss in [Loss::Dropped, Loss::Missing, Loss::Early, Loss::Uncovered] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut attempt = writer.start(&mut prep).unwrap();
        let pin = bench.pin();
        assert!(bench.commit(&mut attempt, 102).unwrap().1.is_some());
        match loss {
            Loss::Dropped => {}
            Loss::Missing => assert_eq!(attempt.record(None).unwrap().state, "unknown"),
            Loss::Early => assert_eq!(
                attempt.record(receipt(pin, 101)),
                Err(WriterError::WrittenBeforeDispatch)
            ),
            Loss::Uncovered => {
                assert_eq!(
                    attempt.record(receipt(pin, 104)).unwrap().reason,
                    "confirmed"
                );
                bench.host.tick(120).unwrap();
                let watch = attempt
                    .watch(
                        &bench.host,
                        &bench.lease,
                        check(pin, 120),
                        |name| evidence(pin, 120)(name).filter(|_| name != UPSTREAM),
                        fact,
                    )
                    .unwrap();
                assert_eq!(watch.reason, "guard_missing");
                assert_eq!(attempt.condition(&watch), Some(UPSTREAM));
            }
        }
        drop(attempt);
        bench.host.tick(125).unwrap();
        writer
            .deliver(route(Role::Provider), key(), &propose(4), || 125)
            .unwrap();
        bench.intent["seq"] = json!(4);
        assert_eq!(
            writer.start(&mut bench.prepare()).err(),
            Some(WriterError::Unresolved),
            "{loss:?}"
        );
        assert_eq!(writer.endpoint().resource().pending().unwrap().seq, 4);
        assert_eq!(device.calls, 1);
        assert_eq!(bench.host.owner_of("hand.left"), Some("grip"));
    }
}

#[test]
fn next_dispatch_must_wait_for_the_measured_write_plus_a_full_tick() {
    for d in [112, 113] {
        let mut bench = Bench::new();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut first = writer.start(&mut prep).unwrap();
        let write = bench.commit(&mut first, 100).unwrap().1.unwrap();
        assert_eq!(write.ends_ns, 103);
        assert_eq!(
            first.record(receipt(bench.pin(), 110)).unwrap().reason,
            "confirmed"
        );
        drop(first);
        assert_eq!(
            writer.deliver(route(Role::Provider), key(), &propose(4), || 109),
            Err(WriterError::Base(Error::ClockRegression))
        );
        bench.host.tick(111).unwrap();
        writer
            .deliver(route(Role::Provider), key(), &propose(4), || 111)
            .unwrap();
        bench.intent["seq"] = json!(4);
        let mut prep = bench.prepare();
        let mut second = writer.start(&mut prep).unwrap();
        let result = bench.commit(&mut second, d);
        if d == 112 {
            assert_eq!(result.err(), Some(WriterError::Base(Error::Overlap)));
        } else {
            let write = result.unwrap().1.unwrap();
            assert_eq!((write.seq, write.starts_ns, write.ends_ns), (4, 113, 116));
            assert_eq!(
                second.record(receipt(bench.pin(), 113)).unwrap().reason,
                "confirmed"
            );
        }
        assert!(second.endpoint().resource().pending().is_none());
        drop(second);
        assert_eq!(device.calls, if d == 112 { 1 } else { 2 });
    }
}

#[test]
fn supervision_must_extend_strictly_beyond_the_measured_tick_before_reuse() {
    // Write at 114, tick ends at 117. next_ns equal to 117 is insufficient.
    for (period, renew, allowed) in [
        (16, false, false),
        (17, false, false),
        (18, false, true),
        (17, true, true),
    ] {
        let mut bench = Bench::new();
        bench.intent["watch_ns"] = json!(period.to_string());
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut first = writer.start(&mut prep).unwrap();
        let (decision, write) = bench.commit(&mut first, 100).unwrap();
        assert!(write.is_some());
        assert_eq!(decision.next_ns, Some(100 + period));
        let pin = bench.pin();
        assert_eq!(first.record(receipt(pin, 114)).unwrap().reason, "confirmed");
        if renew {
            bench.host.tick(114).unwrap();
            let mut renewal = check(pin, 114);
            renewal.bound_ns = Some(1);
            let review = first
                .watch(&bench.host, &bench.lease, renewal, evidence(pin, 114), fact)
                .unwrap();
            assert_eq!(review.next_ns, Some(114 + period));
        }
        drop(first);
        bench.host.tick(118).unwrap();
        writer
            .deliver(route(Role::Provider), key(), &propose(4), || 118)
            .unwrap();
        bench.intent["seq"] = json!(4);
        let expected = (!allowed).then_some(WriterError::Unresolved);
        assert_eq!(writer.start(&mut bench.prepare()).err(), expected);
        assert_eq!(device.calls, 1);
    }
}

#[test]
fn an_unexpected_untimed_write_cannot_reuse_the_previous_dispatch_confirmation() {
    for w in [137, 139] {
        let mut bench = Bench::new();
        let previous_pin = bench.pin();
        let mut device = Device::default();
        let mut writer = bench.writer(&mut device, 90);
        let mut prep = bench.prepare();
        let mut first = writer.start(&mut prep).unwrap();
        assert!(bench.commit(&mut first, 100).unwrap().1.is_some());
        assert_eq!(
            first.record(receipt(bench.pin(), 100)).unwrap().reason,
            "confirmed"
        );
        drop(first);
        bench.host.tick(120).unwrap();
        writer
            .deliver(route(Role::Provider), key(), &propose(4), || 120)
            .unwrap();
        bench.intent["seq"] = json!(4);
        let pin = bench.pin();
        let mut prep = bench.prepare();
        let mut second = writer.start(&mut prep).unwrap();
        let (decision, write) = second
            .commit(
                &bench.host,
                &bench.lease,
                check(pin, 120),
                |_| None,
                fact,
                || panic!("missing guard"),
            )
            .unwrap();
        assert_eq!((decision.reason, write), ("guard_missing", None));
        let mut unexpected = written(pin).unwrap();
        unexpected.at_ns = None;
        let report = second.record(Some(unexpected)).unwrap();
        assert_eq!((report.state, report.reason), ("written", "denied"));
        drop(second);
        writer
            .deliver(route(Role::Provider), key(), &Event::Finish, || 138)
            .unwrap();
        writer
            .deliver(route(Role::Observer), key(), &effect(1, 140, 0), || 140)
            .unwrap();
        for event in [verify(1), Event::Exit(1)] {
            assert_eq!(
                writer.deliver(route(event.role()), key(), &event, || 140),
                Err(WriterError::Unresolved)
            );
        }
        assert_eq!(writer.endpoint().resource().status().phase, Phase::Retiring);
        let correction = receipt(pin, w).unwrap();
        for unrelated in [
            unexpected,
            Actual {
                written: false,
                ..correction
            },
            Actual {
                intent: previous_pin,
                ..correction
            },
            Actual {
                at_ns: Some(MAX_TIME + 1),
                ..correction
            },
        ] {
            assert_eq!(
                writer.resolve_write_time(unrelated),
                Err(WriterError::Changed)
            );
        }
        writer.resolve_write_time(correction).unwrap();
        assert_eq!(
            writer.resolve_write_time(correction),
            Err(WriterError::Changed)
        );
        // Even when w + tick = 140, proof 1 predates the correction.
        assert_eq!(
            writer.deliver(route(Role::Platform), key(), &Event::Exit(1), || 140),
            Err(WriterError::Base(Error::EarlyProof))
        );
        for (proof, at) in [(2, 141), (3, 142)] {
            writer
                .deliver(route(Role::Observer), key(), &effect(proof, at, 0), || at)
                .unwrap();
            assert_eq!(
                writer.deliver(route(Role::Verifier), key(), &verify(proof), || at),
                Err(WriterError::Unresolved)
            );
            let exit = writer.deliver(route(Role::Platform), key(), &Event::Exit(proof), || at);
            if at >= w + 3 {
                exit.unwrap();
                break;
            }
            assert_eq!(exit, Err(WriterError::Base(Error::EarlyProof)));
        }
        let status = writer.endpoint().resource().status();
        assert_eq!(
            (status.phase, status.outcome),
            (Phase::Closed, Outcome::Unknown)
        );
        assert_eq!(device.calls, 1);
    }
}

#[test]
fn c4_requires_the_proof_lower_bound_to_cover_the_measured_or_latest_write_tick() {
    // Both cases dispatch at d = 100. Confirmed w = 110 implies end = 113.
    // Without a receipt the latest possible use is U = 114, hence end = 117.
    for (confirmed, finish, end) in [(true, 111, 113), (false, 115, 117)] {
        for (sampled_ns, error_ns) in [(end - 1, 0), (end, 1), (end, 0)] {
            let mut bench = Bench::new();
            let mut device = Device::default();
            let mut writer = bench.writer(&mut device, 90);
            let mut prep = bench.prepare();
            let mut attempt = writer.start(&mut prep).unwrap();
            assert_eq!(
                bench.commit(&mut attempt, 100).unwrap().1.unwrap().ends_ns,
                103
            );
            if confirmed {
                assert_eq!(
                    attempt.record(receipt(bench.pin(), 110)).unwrap().reason,
                    "confirmed"
                );
            }
            drop(attempt);
            writer
                .deliver(route(Role::Provider), key(), &Event::Finish, || finish)
                .unwrap();
            writer
                .deliver(
                    route(Role::Observer),
                    key(),
                    &effect(1, sampled_ns, error_ns),
                    || 120,
                )
                .unwrap();
            let verify = writer.deliver(route(Role::Verifier), key(), &verify(1), || 120);
            let exit = writer.deliver(route(Role::Platform), key(), &Event::Exit(1), || 120);
            let status = writer.endpoint().resource().status();
            let early = sampled_ns - error_ns < end;
            if !confirmed {
                assert_eq!(verify, Err(WriterError::Unresolved));
            } else if early {
                assert_eq!(verify, Err(WriterError::Base(Error::EarlyProof)));
            } else {
                verify.unwrap();
            }
            if early {
                assert_eq!(exit, Err(WriterError::Base(Error::EarlyProof)));
                assert_eq!(status.phase, Phase::Retiring);
            } else {
                exit.unwrap();
                assert_eq!(status.phase, Phase::Closed);
            }
            assert_eq!(
                status.outcome,
                if confirmed && !early {
                    Outcome::Success
                } else {
                    Outcome::Unknown
                }
            );
            assert_eq!(bench.host.owner_of("hand.left"), Some("grip"));
        }
    }
}

#[test]
fn a_late_receipt_can_narrow_the_c4_window_without_reopening_the_command() {
    let mut bench = Bench::new();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let mut prep = bench.prepare();
    let mut attempt = writer.start(&mut prep).unwrap();
    assert!(bench.commit(&mut attempt, 100).unwrap().1.is_some());
    attempt
        .deliver(route(Role::Provider), key(), &Event::Finish, || 111)
        .unwrap();
    attempt
        .deliver(route(Role::Observer), key(), &effect(1, 113, 0), || 115)
        .unwrap();
    // At this point U + tick is 117, and the dispatch alone cannot prove success.
    assert_eq!(
        attempt.deliver(route(Role::Verifier), key(), &verify(1), || 115),
        Err(WriterError::Unresolved)
    );
    assert_eq!(
        attempt.deliver(route(Role::Platform), key(), &Event::Exit(1), || 115),
        Err(WriterError::Base(Error::EarlyProof))
    );
    let actual = attempt.record(receipt(bench.pin(), 110)).unwrap();
    assert_eq!((actual.state, actual.reason), ("written", "confirmed"));
    // The identical proof now covers w + tick = 113. No new command is sent.
    attempt
        .deliver(route(Role::Verifier), key(), &verify(1), || 116)
        .unwrap();
    attempt
        .deliver(route(Role::Platform), key(), &Event::Exit(1), || 116)
        .unwrap();
    let status = attempt.endpoint().resource().status();
    assert_eq!(
        (status.phase, status.outcome),
        (Phase::Closed, Outcome::Success)
    );
    drop(attempt);
    assert_eq!(device.calls, 1);
}
