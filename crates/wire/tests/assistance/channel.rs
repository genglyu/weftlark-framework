use super::{accepted, bind_read, digest, example, review, standalone_channel};
use serde_json::{Value, json};

#[test]
fn writer_evidence_order_grade_and_channel_retirement_are_separate() {
    let base = example();
    let changed = |key: &str, replacement: Value| {
        let mut a = base["action"]["actual"].clone();
        a[key] = replacement;
        a
    };
    for (actual, state, reason) in [
        (Value::Null, "unknown", "unobserved"),
        (
            changed("intent", digest(&json!("another.action"))),
            "unknown",
            "unrelated",
        ),
        (changed("written", json!(false)), "withheld", "withheld"),
        (changed("at_ns", Value::Null), "written", "untimed"),
        (
            changed("at_ns", json!("312000001")),
            "written",
            "outside_bound",
        ),
        (changed("intact", json!("fail")), "written", "interrupted"),
        (changed("intact", json!("unknown")), "written", "unverified"),
        (base["action"]["actual"].clone(), "written", "confirmed"),
    ] {
        for grade in [None, Some("unknown"), Some("fail"), Some("pass")] {
            for released in [false, true] {
                let mut v = base.clone();
                v["action"]["actual"] = actual.clone();
                if let Some(grade) = grade {
                    v["outcome"]["state"] = json!(grade);
                } else {
                    v["outcome"] = Value::Null;
                }
                if !released {
                    v["channel"]["events"].as_array_mut().unwrap().pop();
                }
                let r = review(&v);
                assert_eq!(
                    r["action"]["actual"],
                    json!({"state":state,"reason":reason})
                );
                assert_eq!(r["admission"], "pass", "{r}");
                assert_eq!(r["channel"], if released { "released" } else { "held" });
                if reason == "confirmed" {
                    assert_eq!(r["outcome"], grade.unwrap_or("unknown"), "{r}");
                } else {
                    assert_ne!(r["outcome"], "pass", "{r}");
                }
            }
        }
    }
}

#[test]
fn a_reconnected_observer_and_failed_release_do_not_release_the_old_claims() {
    let mut v = example();
    let events = v["channel"]["events"].as_array_mut().unwrap();
    let scope = events[0]["scope"].clone();
    events[2] = json!({
        "op":"leave", "scope":scope, "member":"car.D", "incarnation":1, "at_ns":"890000000"
    });
    let mut replacement = events[0].clone();
    replacement["incarnation"] = json!(2);
    replacement["at_ns"] = json!("891000000");
    events.insert(3, replacement);
    events[4]["sampled_ns"] = json!("890000000");
    let directory = standalone_channel(&v);
    assert_eq!(directory["available"], json!({"car.D":2}));
    assert_eq!(directory["results"][4]["code"], "unproved");
    assert_eq!(directory["retiring"], json!(["assist.1"]));
    assert_eq!(
        directory["held"],
        json!({"aisle":"assist.1","observer.stop":"assist.1"})
    );
    assert_eq!(accepted(&v)["channel"], "held");
}

#[test]
fn an_empty_directory_does_not_prove_a_specific_route_was_released() {
    let mut v = example();
    v["channel"]["events"][0]["incarnation"] = json!(2);
    let directory = standalone_channel(&v);
    assert_eq!(directory["results"][1]["code"], "unavailable");
    assert_eq!(directory["held"], json!({}));
    assert_eq!(accepted(&v)["channel"], "unknown");
    for (field, value) in [
        ("route", digest(&json!("other.route"))),
        ("id", json!("other.job")),
        ("observer", json!("car.E")),
        ("channel", json!("side.aisle")),
    ] {
        let mut v = example();
        v["request"][field] = value;
        bind_read(&mut v);
        assert_eq!(standalone_channel(&v)["results"][3]["code"], "ok");
        assert_eq!(accepted(&v)["channel"], "unknown");
    }
}

#[test]
fn another_release_cannot_clear_this_route_and_a_successor_cannot_reopen_it() {
    // The same observer can finish another job on a disjoint aisle first.
    let mut v = example();
    let events = v["channel"]["events"].as_array_mut().unwrap();
    let mut other = events[1..].to_vec();
    other[0]["selection"]["job"] = json!("another");
    other[0]["selection"]["claims"] = json!(["side.aisle"]);
    let pin = digest(&other[0]["selection"]);
    for e in &mut other[1..] {
        e["job"] = json!("another");
        e["pin"] = pin.clone();
    }
    other[2]["members"]["car.D"] = digest(&json!("side.member"));
    other[2]["claims"] = json!({"side.aisle":digest(&json!("side.aisle"))});
    events.truncate(2);
    events.extend(other);
    let directory = standalone_channel(&v);
    assert_eq!(directory["results"][4]["code"], "ok");
    assert_eq!(directory["active"], json!(["assist.1"]));
    assert_eq!(accepted(&v)["channel"], "held");

    // Conversely, a new job taking the very same aisle does not undo this
    // job's successful release. Looking only at the final held map fails.
    let mut v = example();
    let events = v["channel"]["events"].as_array_mut().unwrap();
    let mut next = events[1].clone();
    next["at_ns"] = json!("900000000");
    next["selection"]["job"] = json!("next");
    events.push(next);
    let directory = standalone_channel(&v);
    assert_eq!(directory["held"]["aisle"], "next");
    assert_eq!(accepted(&v)["channel"], "released");
}

#[test]
fn route_selection_keeps_its_own_world_run_and_clock_identity() {
    for (key, replacement) in [
        ("world", json!("physical")),
        ("run", json!("other.run")),
        ("clock", json!("other.clock")),
        ("clock_epoch", json!(6)),
    ] {
        let mut v = example();
        v["channel"]["scope"][key] = replacement;
        let scope = digest(&v["channel"]["scope"]);
        let events = v["channel"]["events"].as_array_mut().unwrap();
        for e in events.iter_mut() {
            e["scope"] = scope.clone();
        }
        events[1]["selection"]["scope"] = scope;
        let route = digest(&events[1]["selection"]);
        events[2]["pin"] = route.clone();
        events[3]["pin"] = route.clone();
        v["request"]["route"] = route;
        bind_read(&mut v);
        assert_eq!(standalone_channel(&v)["results"][3]["code"], "ok");
        assert_eq!(accepted(&v)["channel"], "unknown");
    }
}

#[test]
fn a_directory_accepting_all_keys_cannot_detect_repurposed_exit_proofs() {
    let base = example();
    for path in ["/members/car.D", "/claims/aisle", "/claims/observer.stop"] {
        for replacement in [
            &base["read"]["remote"]["raw"],
            &base["read"]["local"]["raw"],
            &base["read"]["proof"],
            &base["custody"]["conclusion"],
            &base["action"]["actual"]["proof"],
            &base["outcome"]["proof"],
            &digest(&base["action"]),
            &digest(&base["action"]["actual"]),
            &digest(&base["outcome"]),
        ] {
            let mut v = base.clone();
            *v["channel"]["events"][3].pointer_mut(path).unwrap() = replacement.clone();
            let directory = standalone_channel(&v);
            assert_eq!(directory["results"][3]["code"], "ok");
            assert_eq!(directory["held"], json!({}));
            assert_eq!(accepted(&v)["channel"], "held");
        }
    }
    let mut v = base;
    let release = &mut v["channel"]["events"][3];
    release["claims"]["aisle"] = release["members"]["car.D"].clone();
    assert_eq!(standalone_channel(&v)["results"][3]["code"], "ok");
    assert_eq!(accepted(&v)["channel"], "held");
}

#[test]
fn observation_and_action_can_be_absent_even_when_the_aisle_was_returned() {
    let mut v = example();
    for key in ["read", "custody", "action", "outcome"] {
        v[key] = Value::Null;
    }
    assert_eq!(review(&v)["channel"], "released");
    let release = &mut v["channel"]["events"][3];
    release["claims"]
        .as_object_mut()
        .unwrap()
        .remove("observer.stop");
    assert_eq!(standalone_channel(&v)["results"][3]["code"], "incomplete");
    assert_eq!(review(&v)["channel"], "held");
}
