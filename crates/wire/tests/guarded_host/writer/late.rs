//! Late writer evidence can arrive on either side of a new delegation.
use super::super::{Request, catalog, kit};
use super::{
    Bench, Buffer, Device, Digest, Event, Grant, Host, Key, Names, Phase, Refusal, Role, Value,
    Values, WriteAttempt, WriterError, check, classify, effect, evidence, fact, id, installation,
    json, key, observe, propose, receipt, route,
};
use weftlark::usage::{Fact, GuardEvidence};

fn next_grant() -> Event {
    let p = installation(90).profile;
    Event::Delegate(Grant {
        profile: p.profile,
        epoch: p.epoch,
        context: p.context,
        skill: p.skill,
        goal: id("grasp"),
        deadline_ns: 200,
        lower: Values::from_slice(&[-20; 2]).unwrap(),
        upper: Values::from_slice(&[20; 2]).unwrap(),
    })
}

fn exit_before_receipt(bench: &Bench, old: &mut WriteAttempt<'_, &mut Device>) {
    let write = bench.commit(old, 100).unwrap().1.unwrap();
    assert_eq!(write.starts_ns, 100);

    // No receipt yet. The latest use is 114, so the old tick ends by 117.
    for (at, event) in [
        (111, Event::Finish),
        (117, effect(1, 117, 0)),
        (117, Event::Exit(1)),
    ] {
        old.deliver(route(event.role()), key(), &event, || at)
            .unwrap();
    }
    assert_eq!(old.endpoint().resource().status().phase, Phase::Closed);
}

fn new_guards(pin: Digest, accepted: u64, now: u64) -> impl FnMut(&str) -> Option<GuardEvidence> {
    move |name| {
        let mut proof = evidence(pin, now)(name)?;
        if name == "authority" {
            proof.coverage.from_ns = accepted;
        }
        Some(proof)
    }
}

fn new_facts(accepted: u64) -> impl FnMut(&str) -> Option<Fact> {
    move |name| {
        let mut sample = fact(name)?;
        sample.lower_ns = accepted;
        sample.upper_ns = accepted;
        sample.arrived_ns = accepted;
        Some(sample)
    }
}

fn late_receipt(w: u64, successor_active: bool) {
    let mut bench = Bench::new();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let mut prep = bench.prepare();
    let mut old = writer.start(&mut prep).unwrap();
    exit_before_receipt(&bench, &mut old);

    // Same endpoint, action and sequence. Only the grant and its evidence change.
    let next = Key {
        generation: 8,
        ..key()
    };
    let accepted = if successor_active { 117 } else { 119 };
    let events = || [next_grant(), observe(1, accepted), propose(3)];
    if successor_active {
        for event in events() {
            old.deliver(route(event.role()), next, &event, || accepted)
                .unwrap();
        }
    }
    bench.host.tick(119).unwrap();
    let old_pin = bench.pin();
    bench.intent["generation"] = json!(next.generation);
    bench.intent["accepted_ns"] = json!(accepted.to_string());
    bench.intent["guards"]["authority"]["since_ns"] = json!(accepted.to_string());
    let prepared = successor_active.then(|| bench.prepare());
    let report = old.record(receipt(old_pin, w));
    drop(old);
    let conflict = w >= 111;
    if conflict {
        assert_eq!(report, Err(WriterError::WrittenAtOrAfterBarrier));
        assert_eq!(
            bench
                .host
                .prepare_use(&bench.lease, bench.pin(), &bench.intent, classify)
                .err(),
            Some(Refusal::Isolated)
        );
        assert_eq!(
            bench.host.access(&mut bench.lease, 119, |_, _| ()),
            Err(Refusal::Isolated)
        );
    } else {
        assert_eq!(report.unwrap().reason, "confirmed");
    }
    assert_eq!(writer.isolated(), conflict);
    assert_eq!(bench.host.isolated("hand.left"), conflict);
    assert!(!bench.host.isolated("hand.right"));
    assert_eq!(bench.host.owner_of("hand.left"), Some("grip"));
    if !successor_active {
        if conflict {
            assert_eq!(
                writer.deliver(route(Role::Issuer), next, &next_grant(), || accepted),
                Err(WriterError::Unresolved)
            );
            assert_eq!(device.calls, 1);
            return;
        }
        for event in events() {
            writer
                .deliver(route(event.role()), next, &event, || accepted)
                .unwrap();
        }
    }

    let mut prep = prepared.unwrap_or_else(|| bench.prepare());
    if conflict {
        // w = 118 contradicts exit and overlaps the proposed new use at 119.
        assert_eq!(writer.start(&mut prep).err(), Some(WriterError::Unresolved));
        assert_eq!(
            writer.deliver(route(Role::Provider), next, &propose(4), || 119),
            Err(WriterError::Unresolved)
        );
        assert_eq!(writer.endpoint().resource().pending().unwrap().seq, 3);
        for (at, event) in [
            (119, Event::Revoke),
            (121, effect(2, 121, 0)),
            (121, Event::Exit(2)),
        ] {
            writer
                .deliver(route(event.role()), next, &event, || at)
                .unwrap();
        }
        assert_eq!(writer.endpoint().resource().status().phase, Phase::Closed);
        assert!(writer.isolated());
        assert_eq!(device.calls, 1);
        return;
    }

    let pin = bench.pin();
    let mut current = writer.start(&mut prep).unwrap();
    let (_, write) = current
        .commit(
            &bench.host,
            &bench.lease,
            check(pin, 119),
            new_guards(pin, accepted, 119),
            new_facts(accepted),
            || 119,
        )
        .unwrap();
    assert_eq!(write.unwrap().key, next);
    assert_eq!(
        current.record(receipt(pin, 119)).unwrap().reason,
        "confirmed"
    );
    drop(current);
    assert_eq!(device.calls, 2);
}

#[test]
fn a_write_contradicting_exit_isolates_the_receiver_across_generations() {
    for active in [false, true] {
        late_receipt(118, active);
    }
}

#[test]
fn a_late_report_of_a_pre_barrier_write_leaves_the_successor_untouched() {
    for active in [false, true] {
        late_receipt(110, active);
    }
}

fn replace_member(bench: &mut Bench) {
    let host = &mut bench.host;
    let scope = host.scope_id().to_owned();
    let lost = host
        .control(&json!({
            "scope":scope,"op":"leave","at_ns":"117","member":"kit","incarnation":1
        }))
        .unwrap();
    assert!(lost.retired.contains("grip"));
    let proof = "a".repeat(64);
    let release = host
        .control(&json!({
            "scope":scope,"op":"release","at_ns":"118","job":"grip","pin":bench.lease.pin(),
            "sampled_ns":"118","until_ns":"120","clear":"pass",
            "members":{"kit":proof,"camera":proof},
            "claims":{"bench":proof,"hand.left":proof,"hand.right":proof}
        }))
        .unwrap();
    assert_eq!(release.code, "ok");
    let catalog = catalog();
    assert_eq!(host.join("kit", 2, 200, kit(&catalog)).unwrap().code, "ok");
    let req = || Request {
        scope: catalog["scope"].clone(),
        goal: catalog["goal"].clone(),
        at_ns: 118,
        busy: Default::default(),
        budget: 120,
    };
    let review = |_: &str, _: &Value, check: &Value| Some(check.clone());
    let (plan, _) = host
        .preview("next", 200, ["bench".to_owned()].into(), req(), review)
        .unwrap();
    (bench.lease, _) = host.bind(&plan, req(), review, |_, _, _| Some(0)).unwrap();
    bench.intent["membership"] = json!(bench.lease.pin());
    bench.intent["plan"] = plan.selection()["plan"].clone();
    bench.intent["task"] = json!("next");
    bench.intent["generation"] = json!(8);
    bench.intent["accepted_ns"] = json!("119");
    bench.intent["guards"]["authority"]["since_ns"] = json!("119");
    host.tick(119).unwrap();
}

#[test]
fn a_late_conflict_in_a_callback_stops_the_replacement_member() {
    enum During {
        First,
        Clock,
        Watch,
    }
    for during in [During::First, During::Clock, During::Watch] {
        let mut bench = Bench::new();
        let mut old_device = Device::default();
        let mut original = bench.writer(&mut old_device, 90);
        let mut first = bench.prepare();
        let old_pin = bench.pin();
        let mut old = original.start(&mut first).unwrap();
        exit_before_receipt(&bench, &mut old);
        replace_member(&mut bench);
        let mut conflict = || {
            assert_eq!(
                old.record(receipt(old_pin, 118)),
                Err(WriterError::WrittenAtOrAfterBarrier)
            );
        };

        let mut new_device = Device::default();
        let ep = installation(90).open(&mut new_device).unwrap();
        let mut writer = bench.host.writer("kit", 2, ep, Names::default()).unwrap();
        let next = Key {
            task: id("next"),
            generation: 8,
            ..key()
        };
        for event in [next_grant(), observe(1, 119), propose(3)] {
            writer
                .deliver(route(event.role()), next, &event, || 119)
                .unwrap();
        }
        let mut prep = bench.prepare();
        let pin = bench.pin();
        match during {
            During::First => {
                let mut attempt = prep.start().unwrap();
                let result = attempt.first(
                    &bench.host,
                    &mut bench.lease,
                    check(pin, 119),
                    new_guards(pin, 119, 119),
                    |name| {
                        conflict();
                        new_facts(119)(name)
                    },
                    |_| panic!("an isolated port became ready"),
                );
                assert_eq!(result.err(), Some(Refusal::Isolated));
            }
            During::Clock => {
                let mut attempt = writer.start(&mut prep).unwrap();
                let result = attempt.commit(
                    &bench.host,
                    &bench.lease,
                    check(pin, 119),
                    new_guards(pin, 119, 119),
                    new_facts(119),
                    || {
                        conflict();
                        119
                    },
                );
                assert_eq!(result.err(), Some(WriterError::Host(Refusal::Isolated)));
            }
            During::Watch => {
                let mut attempt = writer.start(&mut prep).unwrap();
                let (_, write) = attempt
                    .commit(
                        &bench.host,
                        &bench.lease,
                        check(pin, 119),
                        new_guards(pin, 119, 119),
                        new_facts(119),
                        || 119,
                    )
                    .unwrap();
                assert_eq!(write.unwrap().key, next);
                assert_eq!(
                    attempt.record(receipt(pin, 119)).unwrap().reason,
                    "confirmed"
                );
                bench.host.tick(120).unwrap();
                let result = attempt.watch(
                    &bench.host,
                    &bench.lease,
                    check(pin, 120),
                    new_guards(pin, 119, 120),
                    |name| {
                        conflict();
                        new_facts(119)(name)
                    },
                );
                assert_eq!(result.err(), Some(WriterError::Host(Refusal::Isolated)));
            }
        }
        assert!(writer.isolated());
        assert_eq!(bench.host.owner_of("hand.left"), Some("next"));
        assert_eq!(
            new_device.calls,
            usize::from(matches!(during, During::Watch))
        );
    }
}

fn check_installations(host: &mut Host<Value>, incarnation: u32) {
    let left = installation(90).open(Device::default()).unwrap();
    assert_eq!(
        host.writer("kit", incarnation, left, Names::default())
            .err(),
        Some(Refusal::Isolated)
    );
    let mut other = installation(90);
    other.profile.resource = id("hand.right");
    let right = other.open(Device::default()).unwrap();
    assert!(
        host.writer("kit", incarnation, right, Names::default())
            .is_ok()
    );
}

#[test]
fn local_isolation_after_recycling_the_attempt_only_blocks_affected_paths() {
    let mut bench = Bench::new();
    let mut device = Device::default();
    let mut writer = bench.writer(&mut device, 90);
    let mut prep = bench.prepare();
    let mut old = writer.start(&mut prep).unwrap();
    exit_before_receipt(&bench, &mut old);
    drop(old);
    drop(writer);
    replace_member(&mut bench);

    // Both jobs read the same camera. Only the replacement job uses the hand.
    let host = &mut bench.host;
    let catalog = catalog();
    let request = || Request {
        scope: catalog["scope"].clone(),
        goal: catalog["offers"]["bridge"]["requires"]["ray"].clone(),
        at_ns: 119,
        busy: Default::default(),
        budget: 120,
    };
    let review = |_: &str, _: &Value, check: &Value| Some(check.clone());
    let (camera, _) = host
        .preview(
            "inspect",
            180,
            ["inspection".to_owned()].into(),
            request(),
            review,
        )
        .unwrap();
    let (mut inspection, _) = host
        .bind(&camera, request(), review, |_, _, _| Some(()))
        .unwrap();
    assert!(host.access(&mut bench.lease, 119, |_, _| ()).is_ok());
    assert_eq!(host.isolate("hand left"), Err(Refusal::Invalid));
    assert!(!host.isolated("hand.left"));
    assert_eq!(host.isolate("hand.left"), Ok(true));
    assert_eq!(host.isolate("hand.left"), Ok(false));
    assert_eq!(
        host.access(&mut bench.lease, 119, |_, _| ()),
        Err(Refusal::Isolated)
    );
    assert!(host.access(&mut inspection, 119, |_, _| ()).is_ok());
    assert_eq!(host.owner_of("hand.left"), Some("next"));
    assert_eq!(host.owner_of("inspection"), Some("inspect"));
    check_installations(host, 2);
    assert_eq!(device.calls, 1);
}

#[test]
fn a_replacement_host_can_restore_isolation_before_installing_any_member() {
    let mut host = Host::new(json!({
        "membership":"1","world":"simulation","run":"demo","owner":"lab","clock":"sim","clock_epoch":8
    })).unwrap();
    assert_eq!(host.isolate("hand.left"), Ok(true));
    assert!(host.isolated("hand.left"));
    host.tick(100).unwrap();
    assert_eq!(
        host.join("kit", 1, 200, kit(&catalog())).unwrap().code,
        "ok"
    );
    check_installations(&mut host, 1);
    assert_eq!(host.isolate("hand.left"), Ok(false));
}
