//! Use 2 on the selected Capability / Membership path. All ports are passive.
#[path = "visibility/host.rs"]
mod starts;
#[path = "guarded_host/writer.rs"]
mod writer;

use serde_json::{Value, json};
use weftlark::usage::{Actual, Check, Coverage, Fact, GuardBasis, GuardEvidence};
use weftlark::{Digest, Grade};
use weftlark_wire::{
    capability::{Registration, Request},
    lock::{hex, manifest_id},
    membership::{BoundUse, Host, Lease, PortUse, Refusal, SelectedPort},
    usage::guard_seal,
};

const UPSTREAM: &str = "upstream.camera.calibrated-clock.phase";

fn catalog() -> Value {
    let mut vectors: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/runtime/capability-v1-cases.json"
    ))
    .unwrap();
    vectors["sample"].take()
}

fn port(catalog: &Value, name: &str) -> Registration<Value> {
    let offer = catalog["offers"][name].clone();
    let mut handle = catalog["checks"][name].clone();
    handle["scope"] = json!(hex(&manifest_id(&catalog["scope"])));
    handle["offer"] = json!(hex(&manifest_id(&json!({"id":name,"offer":offer}))));
    handle["until_ns"] = json!("200");
    Registration {
        name: name.to_owned(),
        offer,
        handle,
    }
}

fn kit(catalog: &Value) -> Vec<Registration<Value>> {
    ["catch", "jaw", "memory", "bridge"]
        .map(|name| port(catalog, name))
        .into()
}

// The camera is a read-only upstream of bridge, not a directly claimed resource.
fn cell(camera_until: u64) -> (Host<Value>, Lease<u32>, Value) {
    let catalog = catalog();
    let mut host = Host::new(json!({"membership":"1","world":"simulation","run":"demo",
        "owner":"lab","clock":"sim","clock_epoch":8}))
    .unwrap();
    host.tick(100).unwrap();
    assert_eq!(host.join("kit", 1, 200, kit(&catalog)).unwrap().code, "ok");
    assert_eq!(
        host.join("camera", 4, camera_until, vec![port(&catalog, "beam")])
            .unwrap()
            .code,
        "ok"
    );
    let request = || Request {
        scope: catalog["scope"].clone(),
        goal: catalog["goal"].clone(),
        at_ns: 100,
        busy: Default::default(),
        budget: 120,
    };
    let review = |_: &str, _: &Value, check: &Value| Some(check.clone());
    let (candidate, _) = host
        .preview("grip", 200, ["bench".to_owned()].into(), request(), review)
        .unwrap();
    let (lease, _) = host
        .bind(&candidate, request(), review, |_, _, _| Some(0))
        .unwrap();
    let guard = |source: &str, byte| {
        json!({
            "source":source, "contract":hex(&[byte;32]), "since_ns":"100", "mode":"interlock"
        })
    };
    let intent = json!({
        "use":"2", "pin":hex(&[1;32]), "plan":candidate.selection()["plan"],
        "membership":lease.pin(), "run":"demo", "member":"kit", "resource":"hand.left",
        "task":"grip", "generation":7, "seq":3, "action":hex(&[2;32]), "epoch":2,
        "clock":"sim", "clock_epoch":8, "accepted_ns":"100", "expires_ns":"190",
        "deadline_ns":"200", "plan_until_ns":"200", "tick_ns":"3", "watch_ns":"40",
        "requirements":{"space":{"phase":"continuous", "source":"clear", "clock":"sim",
            "epoch":8, "mapping":hex(&[3;32]), "ttl_ns":"90"}},
        "guards":{"authority":guard("writer",4), (UPSTREAM):guard("beam",5),
            "adapter":guard("bridge",6), "drive":guard("jaw",7)}
    });
    (host, lease, intent)
}

fn live(guard: &str, byte: u8) -> PortUse {
    PortUse::Live {
        guard: guard.to_owned(),
        contract: [byte; 32],
    }
}

fn classify(port: SelectedPort<'_>) -> Option<PortUse> {
    Some(match port.provider {
        "beam" => live(UPSTREAM, 5),
        "bridge" => live("adapter", 6),
        "jaw" => live("drive", 7),
        "catch" | "memory" => PortUse::Snapshot,
        _ => return None,
    })
}

fn check(pin: Digest, at_ns: u64) -> Check {
    Check {
        at_ns,
        current: Some(pin),
        authority: Grade::Pass,
        bound_ns: Some(14),
    }
}

fn evidence(pin: Digest, now: u64) -> impl FnMut(&str) -> Option<GuardEvidence> {
    move |name| {
        Some(GuardEvidence {
            basis: GuardBasis::Monitor,
            coverage: Coverage {
                seal: guard_seal(&pin, name),
                from_ns: 100,
                through_ns: now,
                intact: Grade::Pass,
            },
            protected_until_ns: Some(190),
        })
    }
}

fn fact(name: &str) -> Option<Fact> {
    assert_eq!(name, "space");
    Some(Fact {
        sample: 1,
        evidence: [8; 32],
        mapping: Some([3; 32]),
        lower_ns: 100,
        upper_ns: 100,
        arrived_ns: 100,
        until_ns: 190,
        state: Grade::Pass,
    })
}

fn written(pin: Digest) -> Option<Actual> {
    Some(Actual {
        intent: pin,
        written: true,
        at_ns: Some(114),
        intact: Grade::Pass,
    })
}

fn blocked_first(
    attempt: &mut BoundUse<'_>,
    host: &Host<Value>,
    lease: &mut Lease<u32>,
    pin: Digest,
    at: u64,
) -> Result<&'static str, Refusal> {
    attempt
        .first(host, lease, check(pin, at), evidence(pin, at), fact, |_| {
            panic!("refused candidate reached the endpoint")
        })
        .map(|(decision, _)| decision.reason)
}

#[test]
fn selected_ports_are_classified_in_order_and_live_upstream_is_checked_on_watch() {
    let (mut host, mut lease, intent) = cell(190);
    let pin = manifest_id(&intent);
    let steps = lease.candidate().plan().record()["steps"]
        .as_array()
        .unwrap();
    let mut visited = 0;
    let mut prepared = host
        .prepare_use(&lease, pin, &intent, |port| {
            assert_eq!(port.index, visited);
            assert_eq!(steps[visited]["provider"], port.provider);
            let owner = if port.provider == "beam" {
                ("camera", 4)
            } else {
                ("kit", 1)
            };
            assert_eq!((port.member, port.incarnation), owner);
            visited += 1;
            classify(port)
        })
        .unwrap();
    assert_eq!(visited, 5);
    let installed: Vec<_> = prepared
        .guards()
        .map(|(name, guard)| {
            assert_eq!(guard.intent, pin);
            assert_eq!(guard.seal, guard_seal(&pin, name));
            name
        })
        .collect();
    assert_eq!(installed, ["adapter", "authority", "drive", UPSTREAM]);
    let mut attempt = prepared.start().unwrap();
    let (decision, result) = attempt
        .first(
            &host,
            &mut lease,
            check(pin, 100),
            evidence(pin, 100),
            fact,
            |calls| {
                *calls += 1;
                *calls
            },
        )
        .unwrap();
    assert_eq!((decision.reason, result), ("ok", Some(1)));
    assert_eq!(attempt.record(written(pin)).reason, "confirmed");
    host.tick(120).unwrap();
    let watch = attempt
        .watch(&host, &lease, check(pin, 120), evidence(pin, 120), fact)
        .unwrap();
    assert_eq!(watch.reason, "ok");
    host.tick(130).unwrap();
    let lost = attempt
        .watch(
            &host,
            &lease,
            check(pin, 130),
            |name| evidence(pin, 130)(name).filter(|_| name != UPSTREAM),
            fact,
        )
        .unwrap();
    assert_eq!(lost.reason, "guard_missing");
    assert_eq!(attempt.condition(&lost), Some(UPSTREAM));
    host.tick(131).unwrap();
    let retry = attempt
        .watch(&host, &lease, check(pin, 131), evidence(pin, 131), fact)
        .unwrap();
    assert_eq!(retry.reason, "inactive");
    assert!(prepared.start().is_none());
    assert_eq!(host.owner_of("hand.left"), Some("grip"));
}

#[test]
fn callback_success_is_not_a_writer_receipt() {
    let (mut host, mut lease, intent) = cell(190);
    let pin = manifest_id(&intent);
    let mut prepared = host.prepare_use(&lease, pin, &intent, classify).unwrap();
    let mut attempt = prepared.start().unwrap();
    let (decision, ready) = attempt
        .first(
            &host,
            &mut lease,
            check(pin, 100),
            evidence(pin, 100),
            fact,
            |_| true,
        )
        .unwrap();
    assert_eq!((decision.reason, ready), ("ok", Some(true)));
    let report = attempt.record(None);
    assert_eq!((report.state, report.reason), ("unknown", "unobserved"));
    host.tick(120).unwrap();
    let watch = attempt
        .watch(&host, &lease, check(pin, 120), evidence(pin, 120), fact)
        .unwrap();
    assert_eq!(watch.reason, "inactive");
    assert_eq!(host.owner_of("hand.left"), Some("grip"));
}

#[test]
fn approval_and_current_selection_both_bind_the_installation() {
    let (host, lease, intent) = cell(190);
    let pin = manifest_id(&intent);
    assert_eq!(
        host.prepare_use(&lease, [0; 32], &intent, classify).err(),
        Some(Refusal::Changed)
    );
    for (field, replacement) in [
        ("use", json!("1")),
        ("run", json!("other")),
        ("clock", json!("other")),
        ("clock_epoch", json!(9)),
        ("member", json!("absent")),
        ("member", json!("camera")),
        ("resource", json!("other")),
        ("task", json!("other")),
        ("plan", json!(lease.pin())),
        ("membership", Value::Null),
        ("membership", intent["plan"].clone()),
        ("plan_until_ns", json!("201")),
    ] {
        let mut altered = intent.clone();
        altered[field] = replacement;
        let approved = manifest_id(&altered);
        assert_ne!(approved, pin);
        let refusal = if field == "use" {
            Refusal::Invalid
        } else {
            Refusal::Changed
        };
        assert_eq!(
            host.prepare_use(&lease, approved, &altered, classify).err(),
            Some(refusal),
            "{field} = {}",
            altered[field]
        );
    }
    assert!(host.prepare_use(&lease, pin, &intent, classify).is_ok());
    // The approved job also reserved the bench outside the provider manifests.
    let mut extra = intent;
    extra["resource"] = json!("bench");
    assert!(
        host.prepare_use(&lease, manifest_id(&extra), &extra, classify)
            .is_ok()
    );
}

#[test]
fn a_valid_membership_cannot_skip_or_alias_a_live_upstream() {
    let (host, lease, intent) = cell(190);
    let pin = manifest_id(&intent);
    for (target, invalid, refusal) in [
        ("jaw", Some(PortUse::Snapshot), Refusal::Invalid),
        ("beam", None, Refusal::Invalid),
        ("beam", Some(live("missing", 5)), Refusal::Changed),
        ("beam", Some(live(UPSTREAM, 9)), Refusal::Changed),
        ("beam", Some(live("authority", 4)), Refusal::Changed),
        ("beam", Some(live("adapter", 6)), Refusal::Changed),
    ] {
        assert_eq!(
            host.prepare_use(&lease, pin, &intent, |port| {
                if port.provider == target {
                    invalid.clone()
                } else {
                    classify(port)
                }
            })
            .err(),
            Some(refusal),
            "{target} {invalid:?}"
        );
    }
}

#[test]
fn a_live_directory_without_a_continuous_monitor_never_reaches_the_callback() {
    let (host, mut lease, intent) = cell(190);
    let pin = manifest_id(&intent);
    assert!(host.access(&mut lease, 100, |_, _| ()).is_ok());
    let mut prepared = host.prepare_use(&lease, pin, &intent, classify).unwrap();
    let mut attempt = prepared.start().unwrap();
    let (decision, result) = attempt
        .first(
            &host,
            &mut lease,
            check(pin, 100),
            |name| {
                let mut proof = evidence(pin, 100)(name)?;
                if name == UPSTREAM {
                    proof.basis = GuardBasis::Directory;
                }
                Some(proof)
            },
            fact,
            |_| panic!("directory lookup is not monitor evidence"),
        )
        .unwrap();
    assert_eq!(decision.reason, "guard_indirect");
    assert_eq!(attempt.condition(&decision), Some(UPSTREAM));
    assert!(result.is_none());
    let report = attempt.record(written(pin));
    assert_eq!((report.state, report.reason), ("written", "denied"));
}

#[test]
fn earliest_member_expiry_is_exclusive_even_after_successful_directory_access() {
    // First use is bounded by 100 + 14 + 3. A watch is bounded by 120 + 14.
    for (at, horizon, allowed) in [
        (100, 117, false),
        (100, 118, true),
        (120, 134, false),
        (120, 135, true),
    ] {
        let (mut host, mut lease, intent) = cell(horizon);
        let pin = manifest_id(&intent);
        let mut prepared = host.prepare_use(&lease, pin, &intent, classify).unwrap();
        let mut attempt = prepared.start().unwrap();
        let mut called = false;
        let initial = attempt.first(
            &host,
            &mut lease,
            check(pin, 100),
            evidence(pin, 100),
            fact,
            |_| called = true,
        );
        assert_eq!(called, at != 100 || allowed);
        let ok = if at == 120 {
            assert_eq!(initial.unwrap().0.reason, "ok");
            assert_eq!(attempt.record(written(pin)).reason, "confirmed");
            host.tick(at).unwrap();
            attempt.watch(&host, &lease, check(pin, at), evidence(pin, at), fact)
        } else {
            initial.map(|(decision, _)| decision)
        };
        assert_eq!(host.access(&mut lease, at, |_, until| until), Ok(horizon));
        if allowed {
            assert_eq!(ok.unwrap().reason, "ok");
        } else {
            assert_eq!(ok, Err(Refusal::Membership("expired")));
            // The same member can extend its lifetime, but a rejected
            // candidate cannot be retried under that new horizon.
            let change = host
                .control(&json!({
                    "scope":host.scope_id(), "op":"renew", "at_ns":at.to_string(),
                    "member":"camera", "incarnation":4, "until_ns":"190"
                }))
                .unwrap();
            assert_eq!(change.code, "ok");
            assert_eq!(host.access(&mut lease, at, |_, until| until), Ok(190));
            let retry = if at == 100 {
                blocked_first(&mut attempt, &host, &mut lease, pin, at)
            } else {
                attempt
                    .watch(&host, &lease, check(pin, at), evidence(pin, at), fact)
                    .map(|decision| decision.reason)
            };
            assert_eq!(retry, Ok("inactive"));
        }
    }
}

#[test]
fn host_rejection_consumes_the_attempt_even_if_the_clock_catches_up() {
    let (mut host, mut lease, intent) = cell(190);
    let pin = manifest_id(&intent);
    let mut prepared = host.prepare_use(&lease, pin, &intent, classify).unwrap();
    let mut attempt = prepared.start().unwrap();
    assert_eq!(
        blocked_first(&mut attempt, &host, &mut lease, pin, 101),
        Err(Refusal::Clock)
    );
    host.tick(101).unwrap();
    let retry = blocked_first(&mut attempt, &host, &mut lease, pin, 101);
    assert_eq!(retry, Ok("inactive"));
}

#[test]
fn identical_pins_do_not_bridge_hosts_and_a_departed_port_cannot_resume() {
    let (mut host, mut lease, intent) = cell(190);
    let (other, mut foreign, _) = cell(190);
    let pin = manifest_id(&intent);
    assert_eq!(lease.pin(), foreign.pin());
    assert_eq!(
        other.prepare_use(&lease, pin, &intent, classify).err(),
        Some(Refusal::Membership("unrelated"))
    );
    let mut prepared = host.prepare_use(&lease, pin, &intent, classify).unwrap();
    let mut attempt = prepared.start().unwrap();
    assert_eq!(
        blocked_first(&mut attempt, &other, &mut foreign, pin, 100),
        Err(Refusal::Changed)
    );
    let mut local = host.prepare_use(&lease, pin, &intent, classify).unwrap();
    let retired = host
        .control(&json!({
            "scope":host.scope_id(), "op":"leave", "at_ns":"101", "member":"camera","incarnation":4
        }))
        .unwrap();
    assert!(retired.retired.contains("grip"));
    assert_eq!(
        host.prepare_use(&lease, pin, &intent, classify).err(),
        Some(Refusal::Membership("retiring"))
    );
    let mut current = local.start().unwrap();
    assert_eq!(
        blocked_first(&mut current, &host, &mut lease, pin, 101),
        Err(Refusal::Membership("retiring"))
    );
    let report = current.record(written(pin));
    assert_eq!((report.state, report.reason), ("written", "denied"));
    assert_eq!(host.owner_of("hand.right"), Some("grip"));
}
