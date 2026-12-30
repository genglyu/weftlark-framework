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
