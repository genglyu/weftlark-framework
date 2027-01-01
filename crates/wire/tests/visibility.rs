//! Offline fixtures for independent evidence, observation visibility and Use 2.
#[path = "visibility/active.rs"]
mod active;
#[path = "visibility/origins.rs"]
mod origins;
#[path = "visibility/starts.rs"]
mod starts;
#[path = "visibility/view.rs"]
mod view;

use serde_json::{Value, json};
use weftlark_wire::lock::{hex, manifest_id};

#[test]
fn the_observers_view_and_the_requesters_recovery_are_different_decisions() {
    use weftlark_wire::{usage, visibility};
    let request: Value = serde_json::from_str(include_str!(
        "../../../protocol/examples/cooperation/visibility-example.json"
    ))
    .unwrap();
    let view: Value = serde_json::from_str(include_str!(
        "../../../protocol/examples/cooperation/visibility-view.json"
    ))
    .unwrap();
    let starts: Value = serde_json::from_str(include_str!(
        "../../../protocol/examples/cooperation/visibility-starts.json"
    ))
    .unwrap();
    let result = visibility::review(&request).unwrap();
    let helper = result["holder"].as_str().unwrap();
    assert_eq!(view["source"]["pin"], request["request"]["helpers"][helper]);
    assert_eq!(view["source"]["subject"], request["request"]["requester"]);
    assert_eq!(
        visibility::review_view(&view).unwrap()["allowed"],
        json!(["static_match"])
    );
    assert_eq!(result["recovered"], "pass");
    assert_eq!(usage::review_starts(&starts).unwrap()["first"], "pass");
}

fn digest(v: &Value) -> Value {
    json!(hex(&manifest_id(v)))
}

// Only synthetic histories are rebound. Archived receipts stay untouched.
fn rebind(packet: &mut Value) {
    let intent = digest(&packet["intent"]);
    let step = |c: &mut Value| {
        c["current"] = intent.clone();
        for (k, guard) in c["coverage"].as_object_mut().unwrap() {
            guard["seal"] = digest(&json!({"guard":k,"intent":intent}));
        }
    };
    step(&mut packet["first"]);
    for c in packet["watch"].as_array_mut().unwrap() {
        step(c);
    }
    if !packet["actual"].is_null() {
        packet["actual"]["intent"] = intent;
    }
}
