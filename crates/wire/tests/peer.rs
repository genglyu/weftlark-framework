//! Synthetic, read-only peer observations. The host tests use real port selection.
#[path = "peer/host.rs"]
mod host;

use serde_json::{Value, json};
use weftlark_wire::{
    lock::{hex, manifest_id},
    peer,
};

const EXAMPLE: &str = include_str!("../../../protocol/examples/cooperation/peer-example.json");
const PORTS: &str = include_str!("../../../protocol/examples/cooperation/peer-ports.json");

fn example() -> Value {
    serde_json::from_str(EXAMPLE).unwrap()
}

// Keep one transmission per predicate when varying individual facts.
fn observations() -> (Value, Value) {
    let mut e = example();
    let mut deliveries = e["deliveries"].take();
    deliveries.as_array_mut().unwrap().remove(1);
    (e["question"].take(), deliveries)
}

fn bind_facts(question: &Value, deliveries: &mut Value) {
    let digest = hex(&manifest_id(question));
    for delivery in deliveries.as_array_mut().unwrap() {
        delivery["fact"]["question"] = json!(digest);
    }
}

fn decision(result: &Value, expected: &str, before: &Value) {
    assert_eq!(result["status"], expected, "{result}");
    assert_eq!(&result["before"], before);
    assert!(result["reasons"].is_array());
    if expected == "conditional" {
        assert_eq!(result["after"], result["visual"]);
        assert_eq!(result["after"], json!([result["selected"]]));
        assert!(before.as_array().unwrap().contains(&result["selected"]));
    } else {
        assert!(result["reasons"].as_array().is_some_and(|v| !v.is_empty()));
        assert_eq!(result.get("selected"), Some(&Value::Null));
        assert_eq!(&result["after"], before);
    }
}

fn expect(now: u64, question: &Value, deliveries: &Value, status: &str) -> Value {
    let result = peer::review(now, question, deliveries).unwrap();
    decision(&result, status, &question["before"]);
    result
}

#[test]
fn port_identity_includes_the_interpretation_of_the_measurement() {
    let ports: Value = serde_json::from_str(PORTS).unwrap();
    for role in ["review", "local", "anchor", "relative", "witness"] {
        let mut shape = ports[role].clone();
        let digest = hex(&manifest_id(&shape));
        shape.as_object_mut().unwrap().remove("meaning").unwrap();
        shape["schema"] = json!(digest);
        assert_eq!(peer::port(role), Some(shape));
    }
    assert_eq!(peer::port("command"), None);
}

#[test]
fn forwarding_the_same_original_does_not_add_a_vote() {
    let mut bytes = EXAMPLE.as_bytes().to_vec();
    let reply = peer::reply(&mut bytes);
    let (q, mut d) = observations();
    let first = expect(100, &q, &d, "conditional");
    assert_eq!(first["visual"], json!(["left.B"]));
    assert_eq!(first, reply);
    d.as_array_mut().unwrap().reverse();
    assert_eq!(peer::review(100, &q, &d), Some(first));

    // The anchor and relative relation use the same camera frame.
    // Additional relays cannot replace the separate witness.
    d.as_array_mut().unwrap().remove(0);
    for i in 0..64 {
        let mut relay = d[1].clone();
        relay["via"] = json!(format!("relay.{i}"));
        d.as_array_mut().unwrap().push(relay);
    }
    let no_witness = expect(100, &q, &d, "unknown");
    assert_eq!(no_witness["visual"], json!(["left.B"]));
}

#[test]
fn an_invalid_copy_vetoes_selection_but_preserves_the_valid_projection() {
    for (path, value) in [
        ("/received_ns", "89"),
        ("/fact/observer", "other"),
        ("/fact/until_ns", "100"),
    ] {
        let mut e = example();
        let q = e["question"].take();
        let d = &mut e["deliveries"];
        *d[1].pointer_mut(path).unwrap() = json!(value);
        let result = expect(100, &q, d, "unknown");
        assert_eq!(result["visual"], json!(["left.B"]));
        d.as_array_mut().unwrap().reverse();
        assert_eq!(peer::review(100, &q, d), Some(result));
    }
}

#[test]
fn one_capture_requires_overlapping_sampling_intervals_in_either_order() {
    for later in [0, 1] {
        let (q, mut d) = observations();
        let raw = json!(["2".repeat(64), "5".repeat(64)]);
        d[0]["fact"]["raw"] = raw.clone();
        d[1]["fact"]["raw"] = raw;
        d[later]["fact"]["latest_ns"] = json!("92");
        d[later]["fact"]["sampled_ns"] = json!("90");
        expect(100, &q, &d, "conditional"); // The intervals touch at 90.
        d[later]["fact"]["sampled_ns"] = json!("91");
        let conflict = expect(100, &q, &d, "conflict");
        assert_eq!(conflict["reasons"], json!(["capture_time_conflict"]));
        assert_eq!(conflict.get("visual"), Some(&Value::Null));
        // A bundle with only one acquisition in common also has to agree.
        d[later]["fact"]["raw"] = json!(["5".repeat(64), "6".repeat(64)]);
        assert_eq!(expect(100, &q, &d, "conflict"), conflict);
        d[later]["fact"]["raw"] = json!(["6".repeat(64)]);
        expect(100, &q, &d, "conditional");
    }
}

#[test]
fn support_is_a_join_on_observer_position_then_an_intersection_with_local_prior() {
    let (mut q, mut d) = observations();
    // The relation alone maps two observer positions to different targets.
    for missing in [0, 1] {
        let mut partial = d.clone();
        partial.as_array_mut().unwrap().remove(missing);
        let result = expect(100, &q, &partial, "unknown");
        assert_eq!(result.get("visual"), Some(&Value::Null));
    }
    d[1]["fact"]["support"] = json!([["bay.left", "left.B"], ["bay.left", "right.B"]]);
    assert_eq!(expect(100, &q, &d, "unknown")["visual"], q["before"]);
    q["before"] = json!(["left.B", "third.B"]);
    bind_facts(&q, &mut d);
    expect(100, &q, &d, "conditional");
    for relation in [
        json!([["bay.right", "left.B"]]),
        json!([["bay.left", "right.B"]]),
    ] {
        d[1]["fact"]["support"] = relation;
        expect(100, &q, &d, "conflict");
    }
    q["before"] = json!([]);
    bind_facts(&q, &mut d);
    expect(100, &q, &d, "unknown");
}

#[test]
fn seeing_across_bays_does_not_copy_the_observers_position_to_the_target() {
    let (q, mut d) = observations();
    // Both the observer's anchor and the station place C on the left.
    // The measured relation makes only a target on the right compatible.
    d[1]["fact"]["support"] = json!([["bay.left", "right.B"]]);
    let result = expect(100, &q, &d, "conditional");
    assert_eq!(result["selected"], "right.B");
    assert_eq!(result["after"], json!(["right.B"]));
}

#[test]
fn all_two_bay_support_sets_including_empty_evidence() {
    // The low and high two bits of each relation describe which target
    // positions can be seen from the first and second observer positions.
    fn subset(mask: u8, options: &[&str]) -> Value {
        json!(
            options
                .iter()
                .enumerate()
                .filter_map(|(i, id)| (mask & (1 << i) != 0).then_some(id))
                .collect::<Vec<_>>()
        )
    }
    let places = ["bay.left", "bay.right"];
    let targets = ["left.B", "right.B"];
    let (mut q, mut d) = observations();
    let mut counts = [0; 3];
    for prior in 0..4 {
        q["before"] = subset(prior, &targets);
        bind_facts(&q, &mut d);
        for anchor in 0..4 {
            d[0]["fact"]["support"] = subset(anchor, &places);
            for mask in 0u8..16 {
                let pairs: Vec<_> = (0..4)
                    .filter(|i| mask & (1 << i) != 0)
                    .map(|i| [places[i / 2], targets[i % 2]])
                    .collect();
                d[1]["fact"]["support"] = json!(pairs);
                let left = if anchor & 1 != 0 { mask & 3 } else { 0 };
                let right = if anchor & 2 != 0 { mask >> 2 } else { 0 };
                let visual = prior & (left | right);
                for witness in 0..4 {
                    d[2]["fact"]["support"] = subset(witness, &places);
                    let impossible = prior != 0 && anchor != 0 && mask != 0 && visual == 0;
                    let disagree = anchor != 0 && witness != 0 && witness & anchor == 0;
                    let index = if impossible || disagree {
                        0
                    } else if anchor == witness
                        && anchor.count_ones() == 1
                        && visual.count_ones() == 1
                    {
                        1
                    } else {
                        2
                    };
                    counts[index] += 1;
                    let status = ["conflict", "conditional", "unknown"][index];
                    let result = expect(100, &q, &d, status);
                    assert_eq!(result["visual"], subset(visual, &targets));
                }
            }
        }
    }
    assert_eq!(counts, [254, 48, 722]);
}

#[test]
fn a_second_fact_or_a_different_witness_position_cannot_silently_win() {
    let (q, mut d) = observations();
    for index in 0..3 {
        let mut revised = d[index].clone();
        revised["fact"]["raw"] = json!(["4".repeat(64)]);
        let mut both = d.clone();
        both.as_array_mut().unwrap().push(revised);
        expect(100, &q, &both, "conflict");
        both.as_array_mut().unwrap().reverse();
        expect(100, &q, &both, "conflict");
    }
    d[2]["fact"]["support"] = json!(["bay.right"]);
    expect(100, &q, &d, "conflict");
}

#[test]
fn a_question_without_a_valid_reference_cannot_compare_disagreeing_reports() {
    let mut e = example();
    let q = e["question"].take();
    let d = &mut e["deliveries"];
    d[1]["fact"]["raw"] = json!(["4".repeat(64)]);
    d[3]["fact"]["support"] = json!(["bay.right"]);
    expect(100, &q, d, "conflict");
    for (field, value) in [
        ("alignment", Value::Null),
        ("until_ns", json!("100")),
        ("at_ns", json!("101")),
    ] {
        let mut invalid = q.clone();
        invalid[field] = value;
        bind_facts(&invalid, d);
        assert_eq!(
            expect(100, &invalid, d, "unknown").get("visual"),
            Some(&Value::Null)
        );
    }
    bind_facts(&q, d);
    expect(100, &q, d, "conflict");
}

#[test]
fn independence_requires_disjoint_raw_records_and_dependencies_for_every_source() {
    let (q, d) = observations();
    for source in [&q, &d[0]["fact"], &d[1]["fact"]] {
        for field in ["raw", "roots"] {
            let mut shared = d.clone();
            shared[2]["fact"][field] = source[field].clone();
            let refused = expect(100, &q, &shared, "unknown");
            assert_eq!(refused[format!("shared_{field}")], source[field]);
        }
    }
    for index in 0..3 {
        let mut no_roots = d.clone();
        no_roots[index]["fact"]["roots"] = Value::Null;
        expect(100, &q, &no_roots, "unknown");
    }
    for field in ["alignment", "independence", "roots"] {
        let (mut q, mut d) = observations();
        q[field] = Value::Null;
        bind_facts(&q, &mut d);
        expect(100, &q, &d, "unknown");
    }
}

#[test]
fn role_and_question_identity_are_checked_even_with_full_support() {
    let (q, d) = observations();
    for index in 0..3 {
        for field in ["observer", "observed", "applies_to", "provider", "question"] {
            let mut wrong = d.clone();
            let value = if field == "question" {
                "e".repeat(64)
            } else {
                "other".to_owned()
            };
            wrong[index]["fact"][field] = json!(value);
            expect(100, &q, &wrong, "unknown");
        }
    }
    for field in ["pin", "alignment"] {
        let mut changed = q.clone();
        changed[field] = json!("f".repeat(64));
        expect(100, &changed, &d, "unknown");
    }
}

#[test]
fn equality_and_one_nanosecond_outside_each_observation_window() {
    let (q, d) = observations();
    for index in 0..3 {
        for (field, limit, outside) in [
            ("sampled_ns", "80", "79"),
            ("sampled_ns", "90", "91"),
            ("latest_ns", "88", "87"),
            ("latest_ns", "95", "96"),
            ("received_ns", "90", "89"),
            ("received_ns", "100", "101"),
            ("until_ns", "101", "100"),
        ] {
            let mut packet = d.clone();
            for (value, expected) in [(limit, "conditional"), (outside, "unknown")] {
                let delivery = &mut packet[index];
                if field == "received_ns" {
                    delivery[field] = json!(value);
                } else {
                    delivery["fact"][field] = json!(value);
                }
                expect(100, &q, &packet, expected);
            }
        }
    }
    let (mut q, mut d) = observations();
    for delivery in d.as_array_mut().unwrap() {
        delivery["received_ns"] = json!("95");
    }
    expect(95, &q, &d, "conditional");
    expect(94, &q, &d, "unknown");
    q["until_ns"] = json!("101");
    bind_facts(&q, &mut d);
    expect(100, &q, &d, "conditional");
    expect(101, &q, &d, "unknown");
}

#[test]
fn integer_time_does_not_round_an_expired_frame_back_into_use() {
    for shift in [1u64 << 53, weftlark::MAX_TIME - 120] {
        let (mut q, mut d) = observations();
        let translate = |t: &mut Value| {
            let moved = t.as_str().unwrap().parse::<u64>().unwrap() + shift;
            *t = json!(moved.to_string());
        };
        for key in ["from_ns", "at_ns", "until_ns"] {
            translate(&mut q[key]);
        }
        bind_facts(&q, &mut d);
        for delivery in d.as_array_mut().unwrap() {
            translate(&mut delivery["received_ns"]);
            for key in ["sampled_ns", "latest_ns", "until_ns"] {
                translate(&mut delivery["fact"][key]);
            }
        }
        expect(shift + 114, &q, &d, "conditional");
        expect(shift + 115, &q, &d, "unknown");
        assert!(peer::review(weftlark::MAX_TIME + 1, &q, &d).is_none());
    }
}

#[test]
fn malformed_records_have_no_decision_or_control_fields() {
    let bad = json!({"error":"invalid_peer"});
    let mut duplicate = EXAMPLE.replacen('{', r#"{"now_ns":"100","#, 1).into_bytes();
    assert_eq!(peer::reply(&mut duplicate), bad);
    for (path, replacement) in [
        ("/now_ns", json!(100)),
        ("/now_ns", json!("0100")),
        ("/now_ns", json!("9223372036854775808")),
        ("/question/before", json!(["right.B", "left.B"])),
        ("/question/before", json!(["left.B", "left.B"])),
        ("/question/providers/local", json!("eye.anchor")),
        ("/question/observer", json!("car.B")),
        ("/question/raw", json!([])),
        ("/question/roots", json!([])),
        ("/deliveries/0/fact/raw", json!(["not_a_digest"])),
        ("/deliveries/0/fact/raw", json!([])),
        ("/deliveries/0/fact/roots", json!([])),
        ("/deliveries/2/fact/support", json!([["bay.left"]])),
        (
            "/deliveries/2/fact/support",
            json!([["b", "x"], ["a", "y"]]),
        ),
        (
            "/deliveries/2/fact/support",
            json!([["a", "b"], ["a", "b"]]),
        ),
        ("/deliveries/3/fact/roots", json!(["same", "same"])),
    ] {
        let mut e = example();
        *e.pointer_mut(path).unwrap() = replacement;
        assert_eq!(
            peer::reply(&mut serde_json::to_vec(&e).unwrap()),
            bad,
            "{path}"
        );
    }
    for path in [
        "",
        "/question",
        "/question/providers",
        "/deliveries/0",
        "/deliveries/0/fact",
    ] {
        let mut e = example();
        e.pointer_mut(path).unwrap()["command"] = json!("move");
        assert_eq!(
            peer::reply(&mut serde_json::to_vec(&e).unwrap()),
            bad,
            "{path}"
        );
    }
}
