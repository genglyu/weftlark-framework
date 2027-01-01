//! The reporting ports and the occupied workstation retire independently.
use super::{digest, hex, inquiry, review};
use serde_json::{Value, json};
use weftlark_wire::membership;

fn case() -> Value {
    let batch: Value = serde_json::from_str(include_str!(
        "../../../../protocol/examples/cooperation/inquiry-example.json"
    ))
    .unwrap();
    let history: Value = serde_json::from_str(include_str!(
        "../../../../protocol/examples/cooperation/inquiry-station.json"
    ))
    .unwrap();
    json!({"inquiry":batch, "history":history, "question":"Q2"})
}

fn expect(v: &Value, state: &str) {
    let read = review(&v["inquiry"]);
    let claims = match state {
        "released" => json!([]),
        "held" => json!(["door.C", "tray.C"]),
        "unknown" => Value::Null,
        _ => unreachable!(),
    };
    let r = inquiry::review_station(v).unwrap();
    assert_eq!(
        r,
        json!({
            "error":null,"question":"Q2","answer":read["questions"]["Q2"],"held":read["slots"][1]["held"],
            "station":state,"outstanding":claims
        })
    );
    assert_eq!(
        inquiry::reply_station(&mut serde_json::to_vec(v).unwrap()),
        r
    );
}

#[test]
fn sending_capacity_and_station_claims_have_separate_receipts() {
    let mut v = case();
    expect(&v, "released");
    v["history"]["events"].as_array_mut().unwrap().pop();
    expect(&v, "held");
    v["history"] = Value::Null;
    expect(&v, "unknown");
    for (key, bad) in [("question", json!("absent")), ("history", json!({}))] {
        let mut invalid = v.clone();
        invalid[key] = bad;
        assert!(inquiry::review_station(&invalid).is_none());
        assert_eq!(
            inquiry::reply_station(&mut serde_json::to_vec(&invalid).unwrap()),
            json!({"error":"invalid_inquiry"})
        );
    }
}

#[test]
fn only_the_original_occupancy_counts_even_if_the_station_was_reoccupied() {
    let mut v = case();
    let events = v["history"]["events"].as_array_mut().unwrap();
    let mut next = events[1].clone();
    next["at_ns"] = json!("830000000");
    next["selection"]["job"] = json!("next");
    events.push(next);
    let active = membership::review(&v["history"]).unwrap();
    assert_eq!(active["held"], json!({"door.C":"next","tray.C":"next"}));
    expect(&v, "released");

    let mut v = case();
    let e = &mut v["history"]["events"];
    e[1]["selection"]["plan"] = digest(&json!("another.occupancy"));
    let other = digest(&e[1]["selection"]);
    for i in [2, 3] {
        e[i]["pin"] = other.clone();
    }
    assert_eq!(
        membership::review(&v["history"]).unwrap()["results"][3]["code"],
        "ok"
    );
    expect(&v, "unknown");
}

#[test]
fn sampling_must_follow_the_last_check_or_the_request_if_unanswered() {
    for (checked, cut) in [
        (Some("571000000"), 571_000_000),
        (Some("0"), 300_000_000),
        (None, 300_000_000),
    ] {
        let mut v = case();
        let answers = &mut v["inquiry"]["slots"][1]["answers"];
        match checked {
            Some(t) => answers["Q2"]["checked_ns"] = json!(t),
            None => *answers = json!({}),
        }
        v["history"]["events"][2]["at_ns"] = json!((cut - 2).to_string());
        for delta in [-1, 0, 1] {
            v["history"]["events"][3]["sampled_ns"] = json!((cut + delta).to_string());
            assert_eq!(
                membership::review(&v["history"]).unwrap()["held"],
                json!({})
            );
            expect(&v, if delta > 0 { "released" } else { "held" });
        }
    }
}

#[test]
fn a_rejected_release_already_used_its_proofs() {
    let mut v = case();
    let e = v["history"]["events"].as_array_mut().unwrap();
    let mut failed = e[3].clone();
    failed["clear"] = json!("unknown");
    e.insert(3, failed);
    let d = membership::review(&v["history"]).unwrap();
    assert_eq!(d["results"][3]["code"], "unproved");
    assert_eq!(d["results"][4]["code"], "ok");
    expect(&v, "held");
}

#[test]
fn a_station_release_cannot_repackage_a_capture_from_any_question() {
    let bundle = [7; 32];
    let raw = [8; 32];
    for (slot, q) in [(0, "Q0"), (1, "Q2")] {
        let mut v = case();
        v["inquiry"]["slots"][slot]["answers"][q]["parts"]["C"]["raw"] = json!(hex(&bundle));
        v["history"]["events"][3]["claims"]["tray.C"] = json!(hex(&raw));
        expect(&v, "released");
        let r = inquiry::review_station_with_origins(&v, |key| {
            Some([if *key == bundle { raw } else { *key }].into())
        })
        .unwrap();
        assert_eq!(r["station"], "held");
        assert_eq!(r["outstanding"], json!(["door.C", "tray.C"]));
        assert_eq!(r["answer"]["unique"], "pass");

        // A missing capture weakens only the affected observation.
        let missing = |key: &weftlark::Digest| (*key != bundle).then(|| [*key].into());
        let r = inquiry::review_station_with_origins(&v, missing).unwrap();
        assert_eq!(r["station"], "released");
        assert_eq!(
            r["answer"]["seen"],
            if q == "Q2" { "unknown" } else { "pass" }
        );
        v["history"]["events"][3]["claims"]["tray.C"] = json!(hex(&bundle));
        assert_eq!(
            inquiry::review_station_with_origins(&v, missing).unwrap()["station"],
            "held"
        );
    }
}
