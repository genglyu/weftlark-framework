//! Synthetic, offline review. A locally valid record can still be unrelated
//! to the request, or insufficient to prove a later step in the exchange.
#[path = "assistance/action.rs"]
mod action;
#[path = "assistance/channel.rs"]
mod channel;
#[path = "assistance/custody.rs"]
mod custody;
#[path = "assistance/origins.rs"]
mod origins;

use serde_json::{Value, json};
use weftlark_wire::{
    assistance,
    lock::{hex, manifest_id},
    membership, usage,
};

const EXAMPLE: &str =
    include_str!("../../../protocol/examples/cooperation/assistance-example.json");

fn example() -> Value {
    serde_json::from_str(EXAMPLE).unwrap()
}

fn digest(v: &Value) -> Value {
    json!(hex(&manifest_id(v)))
}

// Rebuild the dependent references when testing semantic changes. A stale
// digest would otherwise fail an earlier check and hide the actual boundary.
fn bind_action(v: &mut Value) {
    let action = &mut v["action"];
    let intent = manifest_id(&action["intent"]);
    let id = json!(hex(&intent));
    let check = |step: &mut Value| {
        step["current"] = id.clone();
        if let Some(coverage) = step.get_mut("coverage").and_then(Value::as_object_mut) {
            for (name, guard) in coverage {
                guard["seal"] = json!(hex(&usage::guard_seal(&intent, name)));
            }
        }
    };
    check(&mut action["first"]);
    for step in action["watch"].as_array_mut().unwrap() {
        check(step);
    }
    if !action["actual"].is_null() {
        action["actual"]["intent"] = id.clone();
    }
    if !v["outcome"].is_null() {
        v["outcome"]["intent"] = id;
    }
}

fn bind_read(v: &mut Value) {
    let request = digest(&v["request"]);
    v["read"]["request"] = request.clone();
    if !v["outcome"].is_null() {
        v["outcome"]["request"] = request;
    }
    let conclusion = digest(&v["read"]);
    v["custody"]["conclusion"] = conclusion.clone();
    v["action"]["intent"]["guards"]["custody"]["contract"] = conclusion;
    v["action"]["first"]["coverage"]["custody"]["proof"] = digest(&v["custody"]);
    bind_action(v);
}

fn standalone_action(v: &Value) -> Value {
    let result = usage::reply_v2(&mut serde_json::to_vec(&v["action"]).unwrap());
    assert_eq!(result["error"], Value::Null, "{result}");
    result
}

fn standalone_channel(v: &Value) -> Value {
    let result = membership::reply(&mut serde_json::to_vec(&v["channel"]).unwrap());
    assert_eq!(result["error"], Value::Null, "{result}");
    result
}

fn review(v: &Value) -> Value {
    let result = assistance::review(v).expect("well-formed assistance history");
    assert_eq!(result.as_object().unwrap().len(), 9);
    assert_eq!(result.get("error"), Some(&Value::Null));
    assert!(matches!(
        result["channel"].as_str(),
        Some("held" | "released" | "unknown")
    ));
    for key in ["read", "custody", "admission", "outcome"] {
        assert!(
            matches!(result[key].as_str(), Some("pass" | "fail" | "unknown")),
            "{key}: {result}"
        );
    }
    let conclusion = if result["read"] == "pass" {
        digest(&v["read"])
    } else {
        Value::Null
    };
    assert_eq!(result.get("conclusion"), Some(&conclusion));
    let action = if v["action"].is_null() {
        Value::Null
    } else {
        standalone_action(v)
    };
    assert_eq!(result.get("action"), Some(&action));
    assert!(result["reasons"].is_array());
    result
}

fn accepted(v: &Value) -> Value {
    let result = review(v);
    for key in ["read", "custody", "admission", "outcome"] {
        assert_eq!(result[key], "pass", "{key}: {result}");
    }
    result
}

fn denied_despite_use(v: &Value) -> Value {
    let result = review(v);
    assert_eq!(result["action"]["first"]["verdict"], "pass", "{result}");
    assert_eq!(result["action"]["actual"]["reason"], "confirmed");
    assert_ne!(result["admission"], "pass", "{result}");
    assert_ne!(result["outcome"], "pass", "{result}");
    assert!(!result["reasons"].as_array().unwrap().is_empty());
    result
}

#[test]
fn later_action_can_follow_an_expired_read_only_under_continuous_custody() {
    let mut v = example();
    bind_read(&mut v);
    assert_eq!(v, example());
    assert_eq!(
        v["request"]["route"],
        digest(&v["channel"]["events"][1]["selection"])
    );
    assert_eq!(v["request"]["until_ns"], "273000000");
    assert_eq!(v["request"]["decision_ns"], "300000000");
    let r = accepted(&v);
    assert_eq!(r["channel"], "released");
    assert_eq!(
        r["action"]["actual"],
        json!({"state":"written", "reason":"confirmed"})
    );
    assert_eq!(r, assistance::reply(&mut EXAMPLE.as_bytes().to_vec()));
}

#[test]
fn an_absent_archive_is_distinct_from_an_empty_or_invalid_history() {
    let mut v = example();
    for name in ["read", "custody", "action", "channel", "outcome"] {
        v[name] = Value::Null;
    }
    let result = review(&v);
    for name in ["read", "custody", "admission", "channel", "outcome"] {
        assert_eq!(result[name], "unknown");
    }
    for name in ["request", "read", "custody", "action", "channel", "outcome"] {
        let mut broken = v.clone();
        broken.as_object_mut().unwrap().remove(name);
        invalid(&broken);
        broken[name] = json!({});
        invalid(&broken);
    }
}

fn invalid(v: &Value) {
    assert_eq!(assistance::review(v), None);
    assert_eq!(
        assistance::reply(&mut serde_json::to_vec(v).unwrap()),
        json!({"error":"invalid_assistance"})
    );
}

#[test]
fn nested_schemas_and_escaped_duplicate_keys_are_rejected_before_evaluation() {
    for path in [
        "/request",
        "/read/remote",
        "/custody/segments/1",
        "/action/actual",
        "/channel/events/0",
        "/outcome",
    ] {
        let mut v = example();
        v.pointer_mut(path).unwrap()["extra"] = Value::Null;
        invalid(&v);
    }
    let original = serde_json::to_string(&example()).unwrap();
    let duplicate = original.replacen(r#""keeper":"#, r#""k\u0065eper":"fixture","keeper":"#, 1);
    assert_ne!(duplicate, original);
    assert_eq!(
        assistance::reply(&mut duplicate.into_bytes()),
        json!({"error":"invalid_assistance"})
    );
}

#[test]
fn a_valid_use_one_record_cannot_replace_the_installed_guarded_profile() {
    let mut v = example();
    let action = &mut v["action"];
    action["intent"]["use"] = json!("1");
    action["intent"].as_object_mut().unwrap().remove("guards");
    action["first"].as_object_mut().unwrap().remove("coverage");
    bind_action(&mut v);
    let basic = usage::reply(&mut serde_json::to_vec(&v["action"]).unwrap());
    assert_eq!(basic["actual"]["reason"], "confirmed");
    invalid(&v);
}

#[test]
fn read_deadline_is_exclusive_for_worst_case_use_of_the_earliest_sample() {
    // The read was actually used at 271ms. The reader must establish that it
    // would still be valid at 272ms, the last permitted point of use.
    for (path, equality, offset) in [
        ("/request/until_ns", 272_000_000u64, 1i64),
        ("/request/ttl_ns", 234_000_000, 1),
        ("/read/remote/lower_ns", 22_000_000, 1),
        ("/read/local/lower_ns", 22_000_000, 1),
        ("/read/bound_ns", 3_000_000, -1),
    ] {
        for shift in [-offset, 0, offset] {
            let mut v = example();
            *v.pointer_mut(path).unwrap() =
                json!(equality.checked_add_signed(shift).unwrap().to_string());
            bind_read(&mut v);
            if shift == offset {
                accepted(&v);
            } else {
                assert_eq!(denied_despite_use(&v)["read"], "unknown", "{path}");
            }
        }
    }
    let mut v = example();
    v["request"]["ttl_ns"] = json!(i64::MAX.to_string());
    bind_read(&mut v);
    accepted(&v); // lower + ttl exceeds signed time without wrapping.
    v["read"]["bound_ns"] = json!(i64::MAX.to_string());
    bind_read(&mut v);
    assert_eq!(denied_despite_use(&v)["read"], "unknown");
}

#[test]
fn the_receivers_decision_cannot_borrow_later_evidence_or_a_fast_actual_read() {
    for (decision, reason) in [
        ("270999999", Some("not_ready")),
        ("271000000", Some("read_deadline")),
        ("271999999", Some("read_deadline")),
        ("272000000", None),
    ] {
        let mut v = example();
        v["request"]["decision_ns"] = json!(decision);
        bind_read(&mut v);
        if let Some(reason) = reason {
            let r = denied_despite_use(&v);
            assert_eq!(r["read"], "unknown");
            assert!(r["reasons"].as_array().unwrap().contains(&json!(reason)));
        } else {
            accepted(&v);
        }
    }
}

#[test]
fn causal_order_uses_both_processing_paths_and_the_actual_read_deadline() {
    for (path, last, diff) in [
        ("/request/accepted_ns", 38_000_000u64, 1i64),
        ("/read/remote/upper_ns", 192_000_000, 1),
        ("/read/local/upper_ns", 214_000_000, 1),
        ("/read/remote/processed_ns", 195_000_000, 1),
        ("/read/sent_ns", 216_000_000, 1),
        ("/read/arrived_ns", 224_000_000, 1),
        ("/read/local/processed_ns", 224_000_000, 1),
        ("/read/registered_ns", 249_000_000, 1),
        ("/request/ready_by_ns", 249_000_000, -1),
        ("/read/ready_ns", 270_000_000, 1),
        ("/read/checked_ns", 270_000_000, -1),
        ("/read/checked_ns", 271_000_000, 1),
        ("/read/bound_ns", 1_000_000, -1),
    ] {
        let mut v = example();
        *v.pointer_mut(path).unwrap() = json!(last.to_string());
        bind_read(&mut v);
        accepted(&v);
        *v.pointer_mut(path).unwrap() = json!(last.checked_add_signed(diff).unwrap().to_string());
        bind_read(&mut v);
        assert_eq!(denied_despite_use(&v)["read"], "unknown", "{path}");
    }
}

#[test]
fn a_later_success_cannot_repair_unknown_liveness_or_a_different_read() {
    for field in ["live", "seen"] {
        for state in ["fail", "unknown"] {
            let mut v = example();
            v["read"][field] = json!(state);
            bind_read(&mut v);
            assert_eq!(denied_despite_use(&v)["read"], state);
        }
    }
    for path in [
        "/read/pin",
        "/read/mapping",
        "/read/local/raw",
        "/read/proof",
    ] {
        let mut v = example();
        let raw = v["read"]["remote"]["raw"].clone();
        *v.pointer_mut(path).unwrap() = raw;
        bind_read(&mut v);
        assert_ne!(denied_despite_use(&v)["read"], "pass", "{path}");
    }
    let mut v = example();
    v["request"]["tray"] = json!("tray.other");
    assert_ne!(denied_despite_use(&v)["read"], "pass");
    for key in ["mapping", "bound_ns", "used_ns", "proof"] {
        let mut v = example();
        v["read"][key] = Value::Null;
        bind_read(&mut v);
        assert_eq!(denied_despite_use(&v)["read"], "unknown");
    }
}

#[test]
fn malformed_request_times_are_distinct_from_late_or_unobserved_reading() {
    for (key, value) in [
        ("asked_ns", "1000001"),
        ("ttl_ns", "0"),
        ("until_ns", "01"),
        ("decision_ns", "9223372036854775808"),
    ] {
        let mut v = example();
        v["request"][key] = json!(value);
        bind_read(&mut v);
        invalid(&v);
    }
}
