//! Offline Collective 1 indexes. Nothing in this test installs a selection.
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark_wire::collective::sharing::{Catalog, Route};
use weftlark_wire::lock::{hash, hex, manifest_id};

fn blob(bytes: &[u8]) -> String {
    hex(&hash(bytes))
}

fn link(record: &Value) -> Value {
    json!(hex(&manifest_id(record)))
}

fn context(subject: &str) -> Value {
    json!({
        "subject":subject, "world":"simulation", "domain":blob(b"docking"),
        "interface":blob(b"dock.v1"), "structure":blob(b"rigid"),
        "adapter":blob(format!("{subject}.axes").as_bytes()),
        "calibration":blob(format!("{subject}.zero").as_bytes()),
        "members":[]
    })
}

fn unit(ctx: &Value, portable: Value) -> Value {
    let subject = ctx["subject"].as_str().unwrap();
    json!({
        "collective":"1", "context":link(ctx), "portable":portable,
        "local":blob(format!("{subject}.fit").as_bytes())
    })
}

// Use the complete Lock 1 release and Learning 1 selection from the protocol.
// Only one behavior artifact names the Collective 1 unit.
fn source(ctx: &Value, part: &str, portable: Value) -> Value {
    let mut lock: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/runtime/lock-v1-cases.json"
    ))
    .unwrap();
    let mut learning: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/learning/learning-v1-cases.json"
    ))
    .unwrap();
    let mut release = lock["sample"]["release"].take();
    let mut selection = learning["sample"]["seed"].take();
    let unit = unit(ctx, portable);
    for key in ["subject", "domain", "world"] {
        selection[key] = ctx[key].clone();
    }
    release["artifacts"][part] = link(&unit);
    selection["release_id"] = link(&release);
    json!({"selection":selection,"release":release,"context":ctx,"unit":unit})
}

fn memory(ctx: &Value) -> Value {
    source(ctx, "memory", json!({"gate":blob(b"brake")}))
}

fn member(role: &str, subject: &str) -> Value {
    let origin = memory(&context(subject));
    json!({"role":role,"selection":origin["selection"],"context":link(&origin["context"])})
}

#[test]
fn only_the_exact_recipient_unit_and_learning_part_are_eligible() {
    let target = context("receiver");
    let base = unit(&target, json!({}));
    for part in ["", "Memory", "monitor", "verifier", "adapter", "local"] {
        assert!(Catalog::new(&target, &base, part).is_err(), "{part}");
    }
    for (field, value) in [
        ("context", link(&context("other"))),
        ("collective", json!(1)),
        ("local", Value::Null),
        ("portable", json!({"invalid slot":blob(b"brake")})),
        ("portable", json!({"gate":"not.a.digest"})),
        ("extra", json!(false)),
    ] {
        let mut broken = base.clone();
        broken[field] = value;
        assert!(Catalog::new(&target, &broken, "memory").is_err(), "{field}");
    }
    let other = context("source");
    for part in ["skill", "memory", "model", "planner", "arbiter"] {
        let good = source(&other, part, json!({"gate":blob(b"brake")}));
        let wrong = source(
            &other,
            if part == "skill" { "model" } else { "skill" },
            good["unit"]["portable"].clone(),
        );
        let mut c = Catalog::new(&target, &base, part).unwrap();
        assert!(c.offer(&wrong, manifest_id(&wrong)).is_err());
        c.offer(&good, manifest_id(&good)).unwrap();
        assert_eq!(c.lookup("gate").count(), 1);
    }
}

#[test]
fn both_ends_check_group_composition_even_with_fresh_digests() {
    let members = json!([member("left", "cart.a"), member("right", "cart.b")]);
    for mutation in 0..8 {
        let mut team = context("team");
        team["members"] = members.clone();
        match mutation {
            0 => {}
            1 => team["members"].as_array_mut().unwrap().reverse(),
            2 => team["members"][1]["role"] = json!("left"),
            3 => team["members"][1] = member("right", "cart.a"),
            4 => team["members"][1] = member("right", "team"),
            5 => team["members"][1]["selection"]["world"] = json!("physical"),
            6 => team["members"][1]["selection"]["action"] = json!("promote"),
            _ => team["members"][1]["context"] = Value::Null,
        }
        let base = unit(&team, json!({}));
        assert_eq!(Catalog::new(&team, &base, "memory").is_ok(), mutation == 0);
        let target = context("receiver");
        let local = unit(&target, json!({}));
        let origin = memory(&team);
        let mut c = Catalog::new(&target, &local, "memory").unwrap();
        assert_eq!(
            c.offer(&origin, manifest_id(&origin)).is_ok(),
            mutation == 0
        );
        assert_eq!(c.lookup("gate").count(), usize::from(mutation == 0));
    }
}

#[test]
fn route_uses_all_local_slots_and_structure_is_a_separate_question() {
    let target = context("receiver");
    let base = unit(&target, json!({"slow":blob(b"slow"),"stop":blob(b"stop")}));
    for (slots, route) in [
        (
            json!({"slow":blob(b"slow"),"stop":blob(b"stop")}),
            Route::Transfer,
        ),
        (
            json!({"slow":blob(b"slow"),"stop":blob(b"stop"),"gate":blob(b"go")}),
            Route::Transfer,
        ),
        (
            json!({"slow":blob(b"slow"),"other":blob(b"stop")}),
            Route::Merge,
        ),
        (
            json!({"slow":blob(b"slow"),"stop":blob(b"changed")}),
            Route::Merge,
        ),
    ] {
        for same in [true, false] {
            let mut donor = context("source");
            if !same {
                donor["structure"] = json!(blob(b"articulated"));
            }
            let origin = source(&donor, "memory", slots.clone());
            let mut c = Catalog::new(&target, &base, "memory").unwrap();
            c.offer(&origin, manifest_id(&origin)).unwrap();
            let offer = c.lookup("slow").next().unwrap();
            assert_eq!(offer.route(), route);
            assert_eq!(offer.same_structure(), same);
            assert_eq!(offer.origin(), &origin);
            assert_eq!(offer.id(), manifest_id(&origin));
            assert_eq!(c.lookup("Slow").count(), 0);
        }
    }
}

#[test]
fn bad_pins_or_broken_chains_cannot_quarantine_a_verified_source() {
    let target = context("receiver");
    let base = unit(&target, json!({}));
    let ctx = context("donor");
    let good = memory(&ctx);
    let stale = source(&ctx, "memory", json!({"other":blob(b"other")}));
    let mut c = Catalog::new(&target, &base, "memory").unwrap();
    c.offer(&good, manifest_id(&good)).unwrap();
    for wrong_pin in [
        manifest_id(&good),
        manifest_id(&stale["selection"]),
        manifest_id(&stale["release"]),
        manifest_id(&stale["unit"]),
    ] {
        assert!(c.offer(&stale, wrong_pin).is_err());
    }
    let bad: Vec<_> = [
        ("/selection/release_id", link(&good["release"])),
        ("/release/artifacts/memory", link(&good["unit"])),
        ("/unit/context", link(&target)),
        ("/selection/subject", json!("other")),
        ("/selection/domain", json!(blob(b"elsewhere"))),
        ("/selection/world", json!("physical")),
        ("/selection/review", json!(blob(b"review-for-a-seed"))),
        ("/release/lock", json!("2")),
        ("/release/artifacts/monitor", Value::Null),
        ("/context/calibration", json!("not.a.digest")),
        ("/unit/portable", json!({"other":false})),
    ]
    .into_iter()
    .map(|(path, value)| {
        let mut o = stale.clone();
        *o.pointer_mut(path).unwrap() = value;
        // Repair every untested link so the fault remains visible in isolation.
        if path != "/unit/context" {
            o["unit"]["context"] = link(&o["context"]);
        }
        if path != "/release/artifacts/memory" {
            o["release"]["artifacts"]["memory"] = link(&o["unit"]);
        }
        if path != "/selection/release_id" {
            o["selection"]["release_id"] = link(&o["release"]);
        }
        o
    })
    .collect();
    for o in &bad {
        assert!(c.offer(o, manifest_id(o)).is_err());
    }
    c.offer(&good, manifest_id(&good)).unwrap();
    assert_eq!(c.lookup("gate").next().unwrap().id(), manifest_id(&good));
    assert_eq!(c.lookup("other").count(), 0);
}

#[test]
fn a_bad_lock_contract_cannot_take_or_block_a_donors_slot() {
    let target = context("receiver");
    let base = unit(&target, json!({}));
    let mut good = memory(&context("source"));
    // A valid projection need not admit zero as the initial command.
    good["release"]["contract"]["axes"][0]["min"] = json!(5);
    good["selection"]["release_id"] = link(&good["release"]);
    for case in 0..16 {
        let mut bad = good.clone();
        let contract = &mut bad["release"]["contract"];
        let axis = contract["axes"][0].clone();
        let input = contract["inputs"][0].clone();
        match case {
            0 => *contract = json!({"revision":"1"}),
            1 => contract["axes"][0]["initial"] = json!(5),
            2 => contract["axes"] = json!([axis, axis]),
            3 => contract["axes"] = json!([]),
            4 => contract["tick_ns"] = json!("0"),
            5 => contract["ttl_ns"] = json!("0"),
            6 => contract["ttl_ns"] = contract["tick_ns"].clone(),
            7 => contract["axes"][0]["max_step"] = json!(0),
            8 => contract["axes"][0]["max"] = json!(5),
            9 => contract["inputs"] = json!([input, input]),
            10 => contract["axes"][0]["max_step"] = json!(2_147_483_648u64),
            11 => contract["tick_ns"] = json!("01"),
            12 => contract["floor"] = json!(1),
            13 => {
                contract.as_object_mut().unwrap().remove("frame");
            }
            14 => {
                contract["inputs"][0]
                    .as_object_mut()
                    .unwrap()
                    .remove("unit");
            }
            _ => {
                contract["axes"][0].as_object_mut().unwrap().remove("name");
            }
        }
        // The links are correct even for the malformed publication.
        bad["selection"]["release_id"] = link(&bad["release"]);
        for valid_first in [false, true] {
            let mut c = Catalog::new(&target, &base, "memory").unwrap();
            if valid_first {
                c.offer(&good, manifest_id(&good)).unwrap();
            }
            assert!(c.offer(&bad, manifest_id(&bad)).is_err(), "case {case}");
            c.offer(&good, manifest_id(&good)).unwrap();
            assert!(c.lookup("gate").map(|o| o.id()).eq([manifest_id(&good)]));
        }
    }
}

#[test]
fn catalog_order_uses_subject_then_domain_and_replays_are_idempotent() {
    let target = context("receiver");
    let base = unit(&target, json!({}));
    let mut remote = context("A");
    remote["domain"] = json!("f".repeat(64));
    let mut earlier = remote.clone();
    earlier["domain"] = json!("1".repeat(64));
    let mut separate = target.clone();
    separate["domain"] = remote["domain"].clone();
    let mut physical = remote.clone();
    physical["world"] = json!("physical");
    let origins = [
        memory(&earlier),
        memory(&remote),
        source(&context("a"), "memory", json!({"gate":blob(b"other")})),
        memory(&separate),
    ];
    let copies = origins.clone();
    let own = memory(&target);
    let other_world = memory(&physical);
    for order in [[2, 1, 3, 0], [0, 1, 2, 3], [3, 2, 1, 0]] {
        let mut c = Catalog::new(&target, &base, "memory").unwrap();
        assert!(c.offer(&own, manifest_id(&own)).is_err());
        for i in order {
            let pin = manifest_id(&origins[i]);
            c.offer(&origins[i], pin).unwrap();
            c.offer(&copies[i], pin).unwrap();
        }
        assert!(c.offer(&other_world, manifest_id(&other_world)).is_err());
        assert!(
            c.lookup("gate")
                .map(|item| item.id())
                .eq(origins.iter().map(manifest_id))
        );
    }
}

#[test]
fn conflicting_history_removes_every_slot_but_only_for_that_scope() {
    let target = context("receiver");
    let base = unit(&target, json!({}));
    let ctx = context("source");
    let a = source(
        &ctx,
        "memory",
        json!({"gate":blob(b"brake"),"old":blob(b"stop")}),
    );
    let mut b = a.clone();
    b["selection"]["reason"] = json!(blob(b"independent-selection"));
    let mut wrong = ctx.clone();
    wrong["interface"] = json!(blob(b"different-interface"));
    let incompatible = memory(&wrong);
    let changed = source(&ctx, "memory", json!({"new":blob(b"new")}));
    let mut alternate = ctx.clone();
    alternate["domain"] = json!(blob(b"other-domain"));
    let peer = memory(&alternate);
    let another = memory(&context("neighbor"));
    for (first, second) in [
        (&a, &changed),
        (&changed, &a),
        (&a, &b),
        (&a, &incompatible),
        (&incompatible, &a),
    ] {
        let mut c = Catalog::new(&target, &base, "memory").unwrap();
        c.offer(&peer, manifest_id(&peer)).unwrap();
        assert_eq!(
            c.offer(first, manifest_id(first)).is_err(),
            first == &incompatible
        );
        if first == &incompatible {
            assert!(c.offer(first, manifest_id(first)).is_err());
            assert!(c.lookup("gate").map(|o| o.id()).eq([manifest_id(&peer)]));
        }
        assert_eq!(
            c.offer(second, manifest_id(second)),
            Err("conflicting_origin")
        );
        c.offer(&another, manifest_id(&another)).unwrap();
        for o in [&a, &changed, &b] {
            assert_eq!(c.offer(o, manifest_id(o)), Err("conflicting_origin"));
        }
        assert_eq!(c.lookup("old").count(), 0);
        assert_eq!(c.lookup("new").count(), 0);
        assert!(
            c.lookup("gate")
                .map(|o| o.id())
                .eq([manifest_id(&another), manifest_id(&peer)])
        );
    }
    // A new externally checked snapshot can start from one unambiguous choice.
    let mut next = Catalog::new(&target, &base, "memory").unwrap();
    next.offer(&a, manifest_id(&a)).unwrap();
    assert_eq!(next.lookup("old").count(), 1);
}

#[test]
fn a_portable_alias_cannot_disclose_a_known_private_object() {
    let target = context("receiver");
    let base = unit(&target, json!({}));
    let donor = context("source");
    let o = memory(&donor);
    for private in [
        &o["unit"]["local"],
        &donor["adapter"],
        &donor["calibration"],
    ] {
        let alias = source(
            &donor,
            "memory",
            json!({"public":blob(b"public"),"copy":private}),
        );
        let mut c = Catalog::new(&target, &base, "memory").unwrap();
        assert!(c.offer(&alias, manifest_id(&alias)).is_err());
        assert_eq!(c.lookup("public").count(), 0);
        assert_eq!(c.lookup("copy").count(), 0);
    }
}

#[test]
fn fetch_checks_raw_bytes_once_per_content_and_returns_only_complete_packages() {
    let target = context("receiver");
    let base = unit(&target, json!({}));
    let bytes = b"\0\xff\r\n";
    let slots =
        json!({"gate":blob(bytes),"copy":blob(bytes),"empty":blob(b""),"stop":blob(b"stop")});
    let origin = source(&context("donor"), "memory", slots);
    let archive = BTreeMap::from([
        (blob(bytes), bytes.to_vec()),
        (blob(b""), Vec::new()),
        (blob(b"stop"), b"stop".to_vec()),
    ]);
    let mut c = Catalog::new(&target, &base, "memory").unwrap();
    c.offer(&origin, manifest_id(&origin)).unwrap();
    let offer = c.lookup("gate").next().unwrap();
    for key in archive.keys() {
        for bad in [None, Some(b"damaged".to_vec())] {
            assert!(
                offer
                    .fetch(|d| if d == key {
                        bad.clone()
                    } else {
                        Some(archive[d].clone())
                    })
                    .is_err()
            );
        }
    }
    let mut requested = BTreeSet::new();
    let fetched = offer
        .fetch(|d| {
            assert!(requested.insert(d.to_owned()));
            Some(archive[d].clone())
        })
        .unwrap();
    assert_eq!(fetched, archive);
    assert_eq!(requested, archive.into_keys().collect());
}
