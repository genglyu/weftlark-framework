use super::{accepted, bind_action, bind_read, denied_despite_use, digest, example, review};
use serde_json::{Value, json};

#[test]
fn no_action_requires_coverage_to_the_decision_not_a_future_first_check() {
    for end in [299_999_999, 300_000_000, 300_000_001, 310_000_001] {
        let mut v = example();
        v["custody"]["through_ns"] = json!(end.to_string());
        v["custody"]["segments"][1]["through_ns"] = json!(end.to_string());
        bind_read(&mut v);
        assert_ne!(denied_despite_use(&v)["custody"], "pass");
        v["action"] = Value::Null;
        v["outcome"] = Value::Null;
        let result = review(&v);
        let expected = if end == 300_000_000 {
            "pass"
        } else {
            "unknown"
        };
        assert_eq!(result["custody"], expected);
        assert_eq!(result["admission"], "unknown");
        assert_eq!(result["outcome"], "unknown");
        assert_eq!(result["channel"], "released");
    }
}

#[test]
fn consecutive_intervals_must_meet_or_overlap_at_every_handoff() {
    for boundary in [
        271_000_001,
        272_000_000,
        299_999_999,
        300_000_000,
        309_999_998,
    ] {
        for delta in [-1, 0, 1] {
            let mut v = example();
            v["custody"]["segments"][0]["through_ns"] = json!(boundary.to_string());
            v["custody"]["segments"][1]["from_ns"] = json!((boundary + delta).to_string());
            bind_read(&mut v);
            if delta == 1 {
                assert_eq!(denied_despite_use(&v)["custody"], "unknown");
            } else {
                accepted(&v);
            }
        }
    }
    for (path, value) in [
        ("/custody/segments/0/from_ns", "271000001"),
        ("/custody/segments/1/through_ns", "309999999"),
    ] {
        let mut v = example();
        *v.pointer_mut(path).unwrap() = json!(value);
        bind_read(&mut v);
        assert_ne!(denied_despite_use(&v)["custody"], "pass");
    }
}

#[test]
fn returning_to_a_good_endpoint_cannot_clear_an_interruption_or_missing_evidence() {
    for state in ["fail", "unknown"] {
        let mut v = example();
        // Passing observations on both sides and full interval coverage still
        // leave an explicit contrary report inside the first interval.
        let dissent = json!({
            "from_ns":"279999999","through_ns":"280000000",
            "proof":digest(&json!("interruption")),"state":state
        });
        v["custody"]["segments"]
            .as_array_mut()
            .unwrap()
            .insert(1, dissent);
        bind_read(&mut v);
        assert_eq!(denied_despite_use(&v)["custody"], state);
    }
    let mut v = example();
    v["custody"]["segments"][0]["proof"] = Value::Null;
    bind_read(&mut v);
    assert_eq!(denied_despite_use(&v)["custody"], "unknown");
    v["custody"]["segments"][1]["state"] = json!("fail");
    bind_read(&mut v);
    assert_eq!(denied_despite_use(&v)["custody"], "fail");
}

#[test]
fn a_long_custody_record_uses_all_segments_and_keeps_the_original_order() {
    const COUNT: usize = 1024;
    let at = |i: usize| (271_000_000 + 39_000_000 * i as u64 / COUNT as u64).to_string();
    let mut v = example();
    v["custody"]["segments"] = Value::Array((0..COUNT).map(|i| {
        json!({"from_ns":at(i), "through_ns":at(i+1), "proof":digest(&json!(i)), "state":"pass"})
    }).collect());
    bind_read(&mut v);
    accepted(&v);
    let mut gap = v.clone();
    gap["custody"]["segments"]
        .as_array_mut()
        .unwrap()
        .remove(COUNT / 2);
    bind_read(&mut gap);
    assert_eq!(denied_despite_use(&gap)["custody"], "unknown");
    v["custody"]["segments"]
        .as_array_mut()
        .unwrap()
        .swap(100, 101);
    bind_read(&mut v);
    assert_ne!(denied_despite_use(&v)["custody"], "pass");
}

#[test]
fn sorting_or_merging_intervals_cannot_repair_a_regressing_history() {
    for (start, end) in [
        ("279000000", "285000000"), // The next start regresses to 278ms.
        ("272000000", "279000000"), // This end regresses from 280ms.
    ] {
        let mut v = example();
        let segments = v["custody"]["segments"].as_array_mut().unwrap();
        segments[1]["from_ns"] = json!("278000000");
        let span = json!({"from_ns":start, "through_ns":end, "state":"pass", "proof":digest(&json!("extra"))});
        segments.insert(1, span);
        bind_read(&mut v);
        assert_eq!(denied_despite_use(&v)["custody"], "unknown");
    }
    let mut v = example();
    v["custody"]["segments"] = json!([]);
    bind_read(&mut v);
    assert_eq!(denied_despite_use(&v)["custody"], "unknown");
}

#[test]
fn each_segment_requires_its_own_proof_and_the_approved_keeper() {
    let source = example();
    for proof in [
        &source["read"]["proof"],
        &source["read"]["remote"]["raw"],
        &source["read"]["local"]["raw"],
        &source["custody"]["conclusion"],
        &source["custody"]["segments"][0]["proof"],
    ] {
        let mut v = source.clone();
        v["custody"]["segments"][1]["proof"] = proof.clone();
        bind_read(&mut v);
        assert_ne!(denied_despite_use(&v)["custody"], "pass");
    }
    let mut v = source;
    v["custody"]["keeper"] = json!("other.fixture");
    bind_read(&mut v);
    assert_ne!(denied_despite_use(&v)["custody"], "pass");
}

#[test]
fn passing_use_checks_cannot_substitute_a_different_keeper_contract_or_coverage() {
    for (path, replacement) in [
        ("/intent/guards/custody/source", json!("other.fixture")),
        ("/intent/guards/custody/mode", json!("invariant")),
        (
            "/intent/guards/custody/contract",
            digest(&json!("another.read")),
        ),
        (
            "/first/coverage/custody/proof",
            digest(&json!("another.custody")),
        ),
    ] {
        let mut v = example();
        *v["action"].pointer_mut(path).unwrap() = replacement;
        bind_action(&mut v);
        denied_despite_use(&v);
    }
    let mut v = example();
    v["action"]["intent"]["guards"]["custody"]["since_ns"] = json!("271000001");
    v["action"]["first"]["coverage"]["custody"]["from_ns"] = json!("271000001");
    bind_action(&mut v);
    denied_despite_use(&v);
    let mut v = example();
    v["action"]["intent"]["guards"]
        .as_object_mut()
        .unwrap()
        .remove("custody");
    v["action"]["first"]["coverage"]
        .as_object_mut()
        .unwrap()
        .remove("custody");
    bind_action(&mut v);
    denied_despite_use(&v);
}
