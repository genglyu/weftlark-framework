use serde_json::{Value, json};
use weftlark::capability::{Live, Loss};
use weftlark_wire::{
    capability,
    lock::{hex, manifest_id},
};

fn snapshot() -> Value {
    let vectors: Value =
        serde_json::from_str(include_str!("../../../protocol/capability-cases.json")).unwrap();
    let mut d = vectors["sample"].clone();
    for (name, offer) in vectors["sample"]["offers"].as_object().unwrap() {
        let check = &mut d["checks"][name];
        check["scope"] = json!(hex(&manifest_id(&vectors["sample"]["scope"])));
        check["offer"] = json!(hex(&manifest_id(&json!({"id":name,"offer":offer}))));
    }
    d
}

#[test]
fn assemble_by_slot_and_stop_on_first_error() {
    let plan = capability::resolve(&snapshot()).unwrap();
    let tree: Result<String, ()> = plan.assemble(|name, slots| {
        let args = slots
            .into_iter()
            .map(|(k, v)| format!("{k}={v}"))
            .collect::<Vec<_>>();
        Ok(format!("{}({})", name, args.join(",")))
    });
    assert_eq!(
        tree.unwrap(),
        "catch(eyes=bridge(ray=beam()),hands=jaw(),learned=memory())"
    );
    let mut calls = Vec::new();
    let failure = plan.assemble(|id, _| {
        calls.push(id.to_owned());
        if id == "beam" {
            Err("disconnected")
        } else {
            Ok(())
        }
    });
    assert_eq!(failure, Err("disconnected"));
    assert!(!calls.iter().any(|id| id == "bridge" || id == "catch"));
}

#[test]
fn watch_uses_the_selected_generation_and_earliest_expiry() {
    let data = snapshot();
    let plan = capability::resolve(&data).unwrap();
    let live = Live {
        binding: [9; 32],
        plan: plan.id(),
        epoch: 2,
    };
    let mut guard = plan.watch(live.binding).unwrap();
    assert_eq!(guard.check(108, Some(live)), Ok(()));
    assert_eq!(guard.check(109, Some(live)), Err(Loss::Expired));
    assert_eq!(
        plan.watch(live.binding).unwrap().check(99, Some(live)),
        Err(Loss::Clock)
    );
}

fn discover(
    tag: u32,
    duplicate: bool,
) -> Result<capability::Catalog<(String, u32)>, capability::Failure> {
    use capability::{Catalog, Registration, Request};
    let d = snapshot();
    let request = Request {
        scope: d["scope"].clone(),
        goal: d["goal"].clone(),
        at_ns: 100,
        busy: Default::default(),
        budget: 60,
    };
    let make = |name: &str| Registration {
        name: name.to_owned(),
        offer: d["offers"][name].clone(),
        handle: (name.to_owned(), tag),
    };
    let ports = d["offers"]
        .as_object()
        .unwrap()
        .keys()
        .map(|key| make(key))
        .chain(duplicate.then(|| make("beam")));
    Catalog::discover(request, ports, |id, _, _| Some(d["checks"][id].clone()))
}

#[test]
fn fresh_registry_uses_new_handles_and_rejects_aliases_and_stale_plans() {
    use capability::{AttachError, Failure};
    assert!(matches!(discover(1, true), Err(Failure::Invalid)));
    let first = discover(1, false).unwrap();
    assert_eq!(first.packet(), &snapshot());
    let plan = first.resolve().unwrap();
    let fresh = discover(2, false).unwrap();
    let (_, root) = fresh
        .attach(plan.id(), |(name, tag), ports| {
            assert_eq!(*tag, 2);
            if name == "catch" {
                assert_eq!(ports["eyes"], "bridge");
            }
            Ok::<_, ()>(name.as_str())
        })
        .unwrap();
    assert_eq!(root, "catch");
    let refusal = fresh.attach::<(), ()>([0; 32], |_, _| panic!("must not connect"));
    assert!(matches!(refusal, Err(AttachError::Changed)));
}
