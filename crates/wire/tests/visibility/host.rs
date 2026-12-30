//! Additional installation vetoes on the same passive five-port cell.
use super::{Refusal, UPSTREAM, cell, check, classify, evidence, fact, hex, manifest_id};
use serde_json::{Value, json};
use weftlark_wire::membership::PortUse;

fn required(intent: &Value) -> Value {
    let mut candidate = intent.clone();
    candidate.as_object_mut().unwrap().remove("guards");
    let mut guards = json!({});
    for (key, source) in [
        ("authority", "writer"),
        (UPSTREAM, "beam"),
        ("adapter", "bridge"),
        ("drive", "jaw"),
    ] {
        guards[key] = json!({
            "source":source,"mode":"interlock","required_from_ns":"100","basis":hex(&[29;32])
        });
    }
    json!({"candidate":hex(&manifest_id(&candidate)), "guards":guards})
}

#[test]
fn rolling_the_clock_contract_does_not_change_when_the_task_needed_it() {
    let (mut host, lease, mut intent) = cell(190);
    let starts = required(&intent);
    host.tick(110).unwrap();
    intent["guards"][UPSTREAM]["since_ns"] = json!("101");
    let approved = manifest_id(&intent);
    assert!(
        host.prepare_use(&lease, approved, &intent, classify)
            .is_ok()
    );
    assert_eq!(
        host.prepare_use_with_starts(&lease, approved, &intent, &starts, classify)
            .err(),
        Some(Refusal::Changed)
    );
    assert_eq!(host.owner_of("hand.left"), Some("grip"));

    // Earlier coverage is sufficient but still needs the new full approval.
    intent["guards"][UPSTREAM]["since_ns"] = json!("99");
    let install = |id| host.prepare_use_with_starts(&lease, id, &intent, &starts, classify);
    assert_eq!(install(approved).err(), Some(Refusal::Changed));
    let prepared = install(manifest_id(&intent)).unwrap();
    let (_, camera) = prepared.guards().find(|(k, _)| *k == UPSTREAM).unwrap();
    assert_eq!(camera.since_ns, 99);
}

#[test]
fn missing_aliased_and_malformed_requirements_cannot_prepare_a_candidate() {
    let (host, lease, intent) = cell(190);
    let starts = required(&intent);
    let id = manifest_id(&intent);
    let refusal = |s: &Value| {
        host.prepare_use_with_starts(&lease, id, &intent, s, classify)
            .err()
    };
    assert_eq!(refusal(&Value::Null), Some(Refusal::Changed));
    for (field, bad) in [
        ("source", json!("wrong.clock")),
        ("required_from_ns", Value::Null),
        ("basis", intent["requirements"]["space"]["mapping"].clone()),
        ("basis", intent["guards"]["adapter"]["contract"].clone()),
        ("basis", starts["candidate"].clone()),
        ("basis", json!(hex(&id))),
    ] {
        let mut wrong = starts.clone();
        wrong["guards"][UPSTREAM][field] = bad;
        assert_eq!(refusal(&wrong), Some(Refusal::Changed));
    }
    let mut bad = starts;
    bad["guards"][UPSTREAM]["required_from_ns"] = json!(100);
    assert_eq!(refusal(&bad), Some(Refusal::Invalid));
}

#[test]
fn the_host_uses_its_current_clock_and_still_requires_live_coverage() {
    let (mut host, mut lease, intent) = cell(190);
    let mut starts = required(&intent);
    starts["guards"][UPSTREAM]["required_from_ns"] = json!("101");
    let id = manifest_id(&intent);
    assert_eq!(
        host.prepare_use_with_starts(&lease, id, &intent, &starts, classify)
            .err(),
        Some(Refusal::Changed)
    );
    host.tick(101).unwrap();
    assert!(
        host.prepare_use_with_starts(&lease, id, &intent, &starts, |_| Some(PortUse::Snapshot))
            .is_err()
    );
    let mut prepared = host
        .prepare_use_with_starts(&lease, id, &intent, &starts, classify)
        .unwrap();
    let mut attempt = prepared.start().unwrap();
    let (d, ready) = attempt
        .first(
            &host,
            &mut lease,
            check(id, 101),
            |key| evidence(id, 101)(key).filter(|_| key != UPSTREAM),
            fact,
            |_| panic!("missing monitor reached callback"),
        )
        .unwrap();
    assert_eq!(d.reason, "guard_missing");
    assert_eq!(attempt.condition(&d), Some(UPSTREAM));
    assert!(ready.is_none());
}
