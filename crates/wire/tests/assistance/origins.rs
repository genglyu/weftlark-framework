//! Different bundle digests can still refer to a common acquisition.
use super::{
    accepted, action::append_watch, assistance, bind_read, example, hex, review, standalone_channel,
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Digest;

type Archive = BTreeMap<Digest, BTreeSet<Digest>>;
const REMOTE: Digest = [1; 32];
const LOCAL: Digest = [2; 32];
const STATION: Digest = [3; 32];
const ENTRY: Digest = [4; 32];
const WATCH: Digest = [5; 32];

fn setup() -> (Value, Archive) {
    let mut v = example();
    v["read"]["remote"]["raw"] = json!(hex(&REMOTE));
    v["read"]["local"]["raw"] = json!(hex(&LOCAL));
    let rules = &mut v["action"]["intent"]["requirements"];
    rules["entry"] = rules["station"].clone();
    rules["entry"]["phase"] = json!("entry");
    let facts = &mut v["action"]["first"]["facts"];
    facts["entry"] = facts["station"].clone();
    facts["entry"]["evidence"] = json!(hex(&ENTRY));
    facts["station"]["evidence"] = json!(hex(&STATION));
    bind_read(&mut v);
    let archive = [REMOTE, LOCAL, ENTRY, STATION, WATCH]
        .into_iter()
        .map(|key| (key, BTreeSet::from([[key[0] + 10; 32], [key[0] + 20; 32]])))
        .collect();
    (v, archive)
}

fn inspect(v: &Value, archive: &Archive) -> Value {
    let ordinary = review(v);
    let result = assistance::review_with_origins(v, |id| archive.get(id).cloned()).unwrap();
    for k in ["error", "read", "conclusion", "action"] {
        assert_eq!(result.get(k), ordinary.get(k), "{k}");
    }
    result
}

fn expanded(v: &Value, archive: &Archive) -> Value {
    let result = inspect(v, archive);
    assert_eq!(result["custody"], "pass");
    assert_eq!(result["channel"], "released");
    result
}

#[test]
fn one_shared_original_between_any_read_and_any_control_fact_is_a_veto() {
    let (mut v, mut archive) = setup();
    assert_eq!(expanded(&v, &archive), accepted(&v));
    for read in [REMOTE, LOCAL] {
        for action in [STATION, ENTRY] {
            let mut aliased = archive.clone();
            let common = *archive[&read].last().unwrap();
            aliased.get_mut(&action).unwrap().insert(common);
            let r = expanded(&v, &aliased);
            assert_eq!(r["admission"], "fail");
            assert_ne!(r["outcome"], "pass");
        }
    }
    // A receipt for use of the earlier read is also not a new capture.
    let receipt = [0x27; 32];
    v["read"]["proof"] = json!(hex(&receipt));
    bind_read(&mut v);
    archive.get_mut(&STATION).unwrap().insert(receipt);
    assert_eq!(expanded(&v, &archive)["admission"], "fail");
}

#[test]
fn missing_and_empty_origin_sets_are_not_disjointness_proofs() {
    let (v, archive) = setup();
    for key in [LOCAL, REMOTE, ENTRY, STATION] {
        let mut missing = archive.clone();
        missing.remove(&key);
        let mut empty = archive.clone();
        empty.insert(key, BTreeSet::new());
        for incomplete in [&missing, &empty] {
            let result = expanded(&v, incomplete);
            assert_eq!(result["admission"], "unknown");
            assert_ne!(result["outcome"], "pass");
        }
    }
}

#[test]
fn an_unresolved_entry_cannot_hide_a_known_stale_station_measurement() {
    let (v, mut archive) = setup();
    archive.remove(&ENTRY);
    let overlapping = *archive[&REMOTE].first().unwrap();
    archive.get_mut(&STATION).unwrap().insert(overlapping);
    assert_eq!(expanded(&v, &archive)["admission"], "fail");
}

fn with_watch() -> (Value, Archive) {
    let (mut v, archive) = setup();
    append_watch(&mut v, "312000000");
    let facts = &mut v["action"]["watch"][0]["facts"];
    facts.as_object_mut().unwrap().remove("entry");
    facts["station"]["sample"] = json!(2);
    facts["station"]["lower_ns"] = json!("309000000");
    facts["station"]["upper_ns"] = json!("309000000");
    facts["station"]["arrived_ns"] = json!("310000000");
    facts["station"]["evidence"] = json!(hex(&WATCH));
    (v, archive)
}

#[test]
fn a_repackaged_or_untraceable_watch_only_vetoes_the_later_outcome() {
    let (v, archive) = with_watch();
    assert_eq!(expanded(&v, &archive)["outcome"], "pass");
    for replacement in [
        None,
        Some(BTreeSet::new()),
        Some(archive[&REMOTE].clone()),
        Some(archive[&LOCAL].clone()),
    ] {
        let mut other = archive.clone();
        other.remove(&WATCH);
        if let Some(origins) = replacement {
            other.insert(WATCH, origins);
        }
        let r = expanded(&v, &other);
        assert_eq!(r["admission"], "pass");
        assert_ne!(r["outcome"], "pass");
    }
}

#[test]
fn a_wrapped_capture_cannot_attest_that_its_read_was_used() {
    let (mut v, archive) = setup();
    for key in [REMOTE, LOCAL] {
        v["read"]["proof"] = json!(hex(archive[&key].first().unwrap()));
        bind_read(&mut v);
        let ordinary = accepted(&v);
        let r = assistance::review_with_origins(&v, |id| archive.get(id).cloned()).unwrap();
        assert_eq!(r["read"], "fail");
        assert_eq!(r["conclusion"], Value::Null);
        assert_eq!(r["admission"], "fail");
        assert_eq!(r["action"], ordinary["action"]);
        assert_ne!(r["outcome"], "pass");
    }
}

#[test]
fn guard_proof_cannot_reuse_an_underlying_control_capture() {
    let (base, archive) = with_watch();
    for (check, key, admission) in [
        ("/first", STATION, "fail"),
        ("/first", ENTRY, "fail"),
        ("/watch/0", STATION, "pass"),
        ("/watch/0", WATCH, "pass"),
    ] {
        let mut v = base.clone();
        let coverage = &mut v["action"].pointer_mut(check).unwrap()["coverage"];
        coverage["authority"]["proof"] = json!(hex(archive[&key].first().unwrap()));
        accepted(&v);
        let r = expanded(&v, &archive);
        assert_eq!(r["admission"], admission);
        assert_ne!(r["outcome"], "pass");
    }
}

#[test]
fn an_original_read_cannot_prove_custody_of_the_tray_after_the_read() {
    let (mut v, archive) = setup();
    for key in [REMOTE, LOCAL] {
        v["custody"]["segments"][1]["proof"] = json!(hex(archive[&key].last().unwrap()));
        bind_read(&mut v);
        accepted(&v); // The direct bundle references differ.
        let r = inspect(&v, &archive);
        assert_eq!(r["custody"], "fail");
        assert_eq!(r["admission"], "fail");
        assert_ne!(r["outcome"], "pass");
    }
}

#[test]
fn underlying_captures_cannot_prove_actual_write_order_completion_or_departure() {
    let (base, archive) = with_watch();
    for key in [REMOTE, LOCAL, STATION, ENTRY, WATCH] {
        for path in [
            "/action/actual/proof",
            "/outcome/proof",
            "/channel/events/3/claims/aisle",
        ] {
            let mut v = base.clone();
            *v.pointer_mut(path).unwrap() = json!(hex(archive[&key].last().unwrap()));
            assert_eq!(accepted(&v)["channel"], "released");
            let r = inspect(&v, &archive);
            assert_eq!(r["admission"], "pass");
            let (channel, outcome) = if path.starts_with("/channel") {
                ("held", "pass")
            } else {
                ("released", "unknown")
            };
            assert_eq!(r["channel"], channel, "{path} for bundle {}", key[0]);
            assert_eq!(r["outcome"], outcome, "{path} for bundle {}", key[0]);
        }
    }
}

#[test]
fn read_only_route_exit_still_requires_independent_proofs() {
    let (mut v, archive) = setup();
    for key in ["custody", "action", "outcome"] {
        v[key] = Value::Null;
    }
    assert_eq!(inspect(&v, &archive)["channel"], "released");
    let selected = v["channel"]["events"][1]["selection"].clone();
    for replacement in [
        json!(hex(archive[&REMOTE].last().unwrap())),
        json!(hex(archive[&LOCAL].last().unwrap())),
        selected["scope"].clone(),
        selected["plan"].clone(),
        selected["members"]["car.D"]["manifest"].clone(),
    ] {
        v["channel"]["events"][3]["members"]["car.D"] = replacement;
        assert_eq!(standalone_channel(&v)["results"][3]["code"], "ok");
        let r = inspect(&v, &archive);
        assert_eq!(r["read"], "pass");
        assert_eq!(r["channel"], "held");
    }
}
