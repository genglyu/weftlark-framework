use serde_json::{Value, json};
use weftlark::capability::{Live, Loss};
use weftlark_wire::{
    capability,
    lock::{hex, manifest_id},
};

fn snapshot() -> Value {
    let vectors: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/runtime/capability-v1-cases.json"
    ))
    .unwrap();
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

mod hotplug {
    use super::*;
    use capability::{Registration, Request};
    use weftlark_wire::membership::{Host, Refusal};

    fn req(at_ns: u64) -> Request {
        let d = snapshot();
        Request {
            scope: d["scope"].clone(),
            goal: d["goal"].clone(),
            at_ns,
            busy: Default::default(),
            budget: 120,
        }
    }

    fn port(name: &str) -> Registration<Value> {
        let d = snapshot();
        Registration {
            name: name.to_owned(),
            offer: d["offers"][name].clone(),
            handle: d["checks"][name].clone(),
        }
    }

    fn review(_: &str, _: &Value, check: &Value) -> Option<Value> {
        Some(check.clone())
    }

    fn cell() -> Host<Value> {
        let mut host = Host::new(json!({"membership":"1","world":"simulation","run":"demo",
            "owner":"lab","clock":"sim","clock_epoch":8}))
        .unwrap();
        host.tick(100).unwrap();
        let ports = ["catch", "jaw", "memory", "bridge"].map(port);
        assert_eq!(host.join("kit", 1, 150, ports.into()).unwrap().code, "ok");
        assert_eq!(
            host.join("camera", 1, 140, vec![port("beam")])
                .unwrap()
                .code,
            "ok"
        );
        host
    }

    #[test]
    fn same_capability_digest_cannot_mask_unplug_between_preview_and_bind() {
        let mut host = cell();
        let (old, _) = host
            .preview("run", 125, Default::default(), req(100), review)
            .unwrap();
        let domain = host.scope_id().to_owned();
        let change=host.control(&json!({"scope":domain,"at_ns":"101","op":"leave","member":"camera","incarnation":1})).unwrap();
        assert!(change.retired.is_empty());
        host.join("camera", 2, 140, vec![port("beam")]).unwrap();
        let (current, _) = host
            .preview("run", 125, Default::default(), req(101), review)
            .unwrap();
        assert_eq!(old.plan().id(), current.plan().id());
        assert_ne!(old.pin(), current.pin());
        assert!(matches!(
            host.bind::<()>(&old, req(101), review, |_, _, _| panic!("old preview")),
            Err(Refusal::Changed)
        ));
        assert!(matches!(
            host.bind::<()>(&current, req(101), review, |_, _, _| None),
            Err(Refusal::Connect)
        ));
        assert!(host.owner_of("hand.left").is_none());
        let (mut lease, catalog) = host
            .bind(&current, req(101), review, |_, _, _| Some(()))
            .unwrap();
        assert_eq!(host.owner_of("hand.left"), Some("run"));
        assert_eq!(catalog["at_ns"], "101");
        assert_eq!(host.next_deadline(), Some(120));
        assert_eq!(host.access(&mut lease, 101, |_, until| until), Ok(120));
        assert_eq!(
            host.access(&mut lease, 102, |_, _| panic!("unpolled")),
            Err(Refusal::Clock)
        );
        host.tick(109).unwrap();
        assert_eq!(
            host.access(&mut lease, 109, |_, _| panic!("late")),
            Err(Refusal::Membership("expired"))
        );
        assert!(host.tick(120).unwrap().retired.contains("run"));
        assert_eq!(host.next_deadline(), Some(140));
    }

    #[test]
    fn unchanged_live_path_is_not_reselected_and_conflicting_drivers_are_rejected() {
        let mut host = cell();
        let (old, _) = host
            .preview("run", 125, ["bench".to_owned()].into(), req(100), review)
            .unwrap();
        assert_eq!(
            old.selection()["claims"],
            json!(["bench", "hand.left", "hand.right"])
        );
        assert_eq!(old.selection()["members"].as_object().unwrap().len(), 2);
        let (mut lease, _) = host
            .bind(&old, req(100), review, |_, _, _| Some(()))
            .unwrap();
        assert!(matches!(
            host.join("unrelated", 1, 150, vec![port("beam")]),
            Err(Refusal::Collision)
        ));
        let mut spare = port("beam");
        spare.name = "spare".to_owned();
        spare.offer["delay_ns"] = json!("1");
        spare.handle["offer"] = json!(hex(&manifest_id(
            &json!({"id":"spare","offer":spare.offer})
        )));
        host.join("extra", 1, 104, vec![spare]).unwrap();
        assert_eq!(host.access(&mut lease, 100, |_, until| until), Ok(120));
        assert!(host.tick(104).unwrap().retired.is_empty());
        assert_eq!(host.access(&mut lease, 104, |_, until| until), Ok(120));
        let changed = host
            .control(
                &json!({"scope":host.scope_id(),"op":"leave","member":"camera",
                                        "incarnation":1,"at_ns":"105"}),
            )
            .unwrap();
        assert_eq!(changed.retired, ["run".to_owned()].into());
        host.join("camera", 2, 160, vec![port("beam")]).unwrap();
        assert_eq!(
            host.access(&mut lease, 105, |_, _| panic!("withdrawn")),
            Err(Refusal::Membership("retiring"))
        );
        drop(lease);
        assert_eq!(host.owner_of("bench"), Some("run"));
    }

    #[test]
    fn handles_do_not_cross_host_instances_even_with_identical_test_scopes() {
        let mut one = cell();
        let mut two = cell();
        let (a, _) = one
            .preview("run", 125, Default::default(), req(100), review)
            .unwrap();
        let (b, _) = two
            .preview("run", 125, Default::default(), req(100), review)
            .unwrap();
        assert_eq!(a.pin(), b.pin());
        assert!(matches!(
            one.bind::<()>(&b, req(100), review, |_, _, _| panic!("unrelated")),
            Err(Refusal::Changed)
        ));
        let _ours = one.bind(&a, req(100), review, |_, _, _| Some(())).unwrap();
        let (mut theirs, _) = two.bind(&b, req(100), review, |_, _, _| Some(())).unwrap();
        assert_eq!(
            one.access(&mut theirs, 100, |_, _| panic!("unrelated")),
            Err(Refusal::Membership("unrelated"))
        );
    }
}
