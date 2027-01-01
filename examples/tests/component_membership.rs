//! Offline binding only. The selected software instances never write to a device.
use serde_json::{Value, json};
use weftlark_component::{Host as Components, Instance, Outcome, Phase};
use weftlark_wire::{
    capability::{Registration, Request},
    lock::{hex, manifest_id},
    membership::{Host, Refusal},
};

fn ready(components: &mut Components<()>, name: &str) -> Instance {
    let id = components.install(name, &[], ()).unwrap();
    components.start(&id, &[]).unwrap();
    assert_eq!(components.started(&id, true), Ok(Phase::Ready));
    id
}

#[test]
fn replacement_cannot_inherit_the_lease_or_release_its_claims() {
    let vectors: Value = serde_json::from_str(include_str!(
        "../../protocol/profiles/runtime/capability-v1-cases.json"
    ))
    .unwrap();
    let d = &vectors["sample"];
    let request = || Request {
        scope: d["scope"].clone(),
        goal: d["goal"].clone(),
        at_ns: 100,
        busy: Default::default(),
        budget: 120,
    };
    let port = |handle: Instance| Registration {
        name: handle.name().to_owned(),
        offer: d["offers"][handle.name()].clone(),
        handle,
    };
    let review = |id: &str, offer: &Value, _: &Instance| {
        let mut check = d["checks"][id].clone();
        check["scope"] = json!(hex(&manifest_id(&d["scope"])));
        check["offer"] = json!(hex(&manifest_id(&json!({"id": id, "offer": offer}))));
        Some(check)
    };
    let mut components = Components::new();
    let mut members = Host::new(json!({
        "membership": "1", "world": "simulation", "run": "demo",
        "owner": "lab", "clock": "sim", "clock_epoch": 8
    }))
    .unwrap();
    members.tick(100).unwrap();
    let kit = ["catch", "jaw", "memory", "bridge"].map(|name| port(ready(&mut components, name)));
    members.join("kit", 1, 150, kit.into()).unwrap();
    let a = ready(&mut components, "beam");
    members
        .join("camera", 1, 140, vec![port(a.clone())])
        .unwrap();
    let (plan, _) = members
        .preview("run", 125, Default::default(), request(), review)
        .unwrap();
    let (mut lease, _) = members
        .bind::<Vec<Instance>>(&plan, request(), review, |_, id, inputs| {
            Some(inputs.into_values().flatten().chain([id.clone()]).collect())
        })
        .unwrap();

    // The member directory has not yet received the loss. Check every selected
    // instance, including the camera upstream of the bridge.
    let mut check = |registry: &Components<()>| {
        members.access(&mut lease, 100, |pins, _| {
            pins.iter()
                .all(|pin| registry.phase(pin) == Ok(Phase::Ready))
        })
    };
    assert_eq!(check(&components), Ok(true));
    components.retire(&a).unwrap();
    assert_eq!(check(&components), Ok(false));
    let cleanup = components.begin_cleanup(&a).unwrap();
    assert_eq!(components.cleaned(&cleanup, Outcome::Done), Ok(Some(())));
    let b = ready(&mut components, "beam");
    assert_ne!(a, b);
    assert_eq!(check(&components), Ok(false));
    assert_eq!(members.owner_of("hand.left"), Some("run"));

    let change = members
        .control(&json!({
            "scope": members.scope_id(), "at_ns": "101", "op": "leave",
            "member": "camera", "incarnation": 1
        }))
        .unwrap();
    assert!(change.retired.contains("run"));
    assert_eq!(
        members.join("camera", 2, 150, vec![port(b)]).unwrap().code,
        "ok"
    );
    assert_eq!(
        members.access(&mut lease, 101, |_, _| panic!("retired selection")),
        Err(Refusal::Membership("retiring"))
    );
    let release = members
        .control(&json!({
            "scope": members.scope_id(), "at_ns": "102", "op": "release",
            "job": "run", "pin": lease.pin(), "members": {}, "claims": {},
            "sampled_ns": "102", "until_ns": "110", "clear": "unknown"
        }))
        .unwrap();
    assert_eq!(release.code, "incomplete");
    drop(lease);
    for hand in ["hand.left", "hand.right"] {
        assert_eq!(members.owner_of(hand), Some("run"));
    }
}
