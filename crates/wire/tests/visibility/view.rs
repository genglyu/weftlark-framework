use super::digest;
use serde_json::{Value, json};
use weftlark::{
    Grade,
    visibility::{DataUse, Purpose},
};
use weftlark_wire::visibility::{reply_view, review_view};

fn raw() -> Value {
    json!({"source":{
        "world":"simulation","run":"delivery","clock":"plant","clock_epoch":4,
        "observer":"A","subject":"B","pin":digest(&json!("camera.A")),
        "frame":"floor","calibration":digest(&json!("alignment")),
        "raw":digest(&json!("original")),"lower_ns":"20","upper_ns":"40","until_ns":"110",
        "streams":{
            "front":{"capture":digest(&json!("front")),"count":4},
            "rear":{"capture":digest(&json!("rear")),"count":3},
            "empty":{"capture":digest(&json!("empty")),"count":0}
        }
    },"steps":[],"now_ns":"50"})
}

fn append(v: &mut Value, front: &[u64], rear: &[u64], until: u64) {
    let src = digest(&v["source"]);
    let steps = v["steps"].as_array_mut().unwrap();
    let parent = steps.last().map_or_else(|| src.clone(), digest);
    let output = digest(&json!(["view", &parent, front, rear, until]));
    steps.push(
        json!({"parent":parent,"output":output,"method":digest(&json!("mask")),
            "relative":{"on":src,"state":"pass","proof":digest(&json!("verified.pose"))},
            "until_ns":until.to_string(),"removed":{"front":front,"rear":rear,"empty":[]}
        }),
    );
}

fn chain() -> Value {
    let mut v = raw();
    append(&mut v, &[1], &[0, 2], 90);
    // Three points survive in front, but index 3 still names the original fourth.
    append(&mut v, &[3], &[], 70);
    v
}

fn valid(v: &Value) -> Value {
    let r = review_view(v).unwrap();
    assert_eq!(r, reply_view(&mut serde_json::to_vec(v).unwrap()));
    assert_eq!(r.get("error"), Some(&Value::Null));
    r
}

fn invalid(v: &Value) {
    assert!(review_view(v).is_none());
    assert_eq!(
        reply_view(&mut serde_json::to_vec(v).unwrap()),
        json!({"error":"invalid_view"})
    );
}

#[test]
fn the_core_never_turns_masking_into_clearance_or_receiver_localization() {
    for derived in [true, false] {
        for matched in [Grade::Pass, Grade::Fail, Grade::Unknown] {
            let policy = DataUse::new(derived, matched);
            assert!(!policy.permits(Purpose::Clearance));
            assert!(!policy.permits(Purpose::ReceiverPose));
            assert_eq!(policy.permits(Purpose::StaticMatch), matched == Grade::Pass);
            assert_eq!(policy.permits(Purpose::HazardInput), !derived);
            for relative in [Grade::Pass, Grade::Fail, Grade::Unknown] {
                let next = policy.derive(relative).derive(Grade::Pass);
                assert!(!next.permits(Purpose::HazardInput));
                assert_eq!(
                    next.permits(Purpose::StaticMatch),
                    matched == Grade::Pass && relative == Grade::Pass
                );
            }
        }
    }
}

#[test]
fn successive_masks_keep_sparse_original_indices_and_exact_parent_counts() {
    let v = chain();
    let first = digest(&v["steps"][0]);
    let last = digest(&v["steps"][1]);
    assert_eq!(
        valid(&v),
        json!({
            "error":null,"root":digest(&v["source"]),"tip":last,"original":7,"remaining":3,
            "streams":{"front":{"original":4,"remaining":2},"rear":{"original":3,"remaining":1},
                       "empty":{"original":0,"remaining":0}},
            "history":[{"tip":first,"before":7,"removed":3,"after":4},{"tip":last,"before":4,"removed":1,"after":3}],
            "match":"pass","allowed":["static_match"],"forbidden":["clearance","hazard_input","receiver_pose"]
        })
    );
    let r = valid(&raw());
    assert_eq!(r["allowed"], json!(["hazard_input", "static_match"]));
    assert_eq!(r["root"], r["tip"]);
}

#[test]
fn masking_nothing_is_still_a_derivation_and_masking_everything_cannot_confirm_a_match() {
    let mut v = raw();
    append(&mut v, &[], &[], 110);
    let r = valid(&v);
    assert_eq!(r["remaining"], 7);
    assert_eq!(r["allowed"], json!(["static_match"]));
    append(&mut v, &[0, 1, 2, 3], &[0, 1, 2], 100);
    let r = valid(&v);
    assert_eq!(r["remaining"], 0);
    assert_eq!(r["match"], "unknown");
    assert_eq!(r["allowed"], json!([]));
    let mut original = raw();
    for input in original["source"]["streams"]
        .as_object_mut()
        .unwrap()
        .values_mut()
    {
        input["count"] = json!(0);
    }
    assert_eq!(valid(&original)["allowed"], json!(["hazard_input"]));
}

#[test]
fn validity_starts_at_the_latest_possible_sample_and_ends_at_the_tightened_deadline() {
    for (at, grade) in [(39, "unknown"), (40, "pass"), (69, "pass"), (70, "unknown")] {
        let mut v = chain();
        v["now_ns"] = json!(at.to_string());
        let r = valid(&v);
        assert_eq!(r["match"], grade);
        assert!(
            r["forbidden"]
                .as_array()
                .unwrap()
                .contains(&json!("hazard_input"))
        );
    }
    let mut stale = raw();
    stale["now_ns"] = json!("110");
    let r = valid(&stale);
    assert_eq!(r["match"], "unknown");
    assert_eq!(r["allowed"], json!(["hazard_input"]));
}

#[test]
fn the_second_view_cannot_repair_a_broken_alignment_or_use_a_different_subject() {
    for (field, change, expected) in [
        ("state", json!("fail"), "fail"),
        ("state", json!("unknown"), "unknown"),
        ("proof", Value::Null, "unknown"),
        ("proof", raw()["source"]["calibration"].clone(), "fail"),
        ("on", digest(&json!("other.subject")), "fail"),
    ] {
        let mut v = raw();
        append(&mut v, &[1], &[], 90);
        v["steps"][0]["relative"][field] = change;
        append(&mut v, &[], &[0], 80);
        let r = valid(&v);
        assert_eq!(r["match"], expected);
        assert_eq!(r["allowed"], json!([]));
    }
    let mut v = chain();
    v["now_ns"] = json!("100"); // Expired, with a known contradiction.
    v["steps"][1]["relative"]["proof"] = v["steps"][0]["output"].clone();
    assert_eq!(valid(&v)["match"], "fail");
}

#[test]
fn broken_chains_and_repeated_or_invalid_original_indices_are_rejected() {
    let base = chain();
    for (path, bad) in [
        ("/steps/1/parent", digest(&base["source"])),
        ("/steps/1/output", base["steps"][0]["output"].clone()),
        ("/steps/1/output", base["source"]["raw"].clone()),
        (
            "/steps/1/output",
            base["steps"][0]["relative"]["proof"].clone(),
        ),
        ("/steps/1/until_ns", json!("91")),
        ("/steps/1/until_ns", json!("40")),
        ("/steps/1/removed", json!({"front":[3],"rear":[]})),
        ("/steps/1/removed/front", json!([1])),
        ("/steps/1/removed/front", json!([0, 0])),
        ("/steps/1/removed/front", json!([2, 0])),
        ("/steps/1/removed/front", json!([4])),
        ("/steps/1/removed/empty", json!([0])),
        ("/steps/1/removed/rear", json!([2])),
        ("/source/clock_epoch", json!(5)),
    ] {
        let mut v = base.clone();
        *v.pointer_mut(path).unwrap() = bad;
        invalid(&v);
    }
    assert_eq!(valid(&raw())["remaining"], 7);
    let mut v = base;
    v["steps"][1]["method"] = v["steps"][0]["relative"]["proof"].clone();
    assert_eq!(valid(&v)["match"], "fail");
}

#[test]
fn counts_and_indices_are_not_limited_by_a_local_vector_or_bit_mask() {
    let mut v = raw();
    let n = u64::MAX - 3;
    v["source"]["streams"]["front"]["count"] = json!(n);
    append(&mut v, &[0, n - 1], &[2], 100);
    let r = valid(&v);
    assert_eq!(r["original"], u64::MAX);
    assert_eq!(r["remaining"], n);
    let mut overflow = raw();
    overflow["source"]["streams"]["front"]["count"] = json!(n + 1);
    invalid(&overflow);
}
