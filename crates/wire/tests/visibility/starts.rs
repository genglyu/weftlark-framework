use super::{digest, rebind};
use serde_json::{Value, json};
use weftlark_wire::{lock::manifest_id, usage};

fn candidate(intent: &Value) -> Value {
    let mut body = intent.clone();
    body.as_object_mut().unwrap().remove("guards").unwrap();
    body
}

fn case() -> Value {
    let mut corpus: Value = serde_json::from_str(include_str!(
        "../../../../protocol/profiles/execution/use-v2-cases.json"
    ))
    .unwrap();
    let mut packet = corpus["sample"].take();
    rebind(&mut packet);
    // The task needs the writer at acceptance and the upstream clock at 14 ns.
    let starts = json!({
        "candidate":digest(&candidate(&packet["intent"])),
        "guards":{
            "authority":{"source":"writer","mode":"interlock","required_from_ns":"10","basis":digest(&json!("grant"))},
            "clock":{"source":"shared.reference","mode":"invariant","required_from_ns":"14","basis":digest(&json!("upstream"))}
        }
    });
    json!({"packet":packet,"starts":starts})
}

fn check(v: &Value, starts: &str, first: &str) -> Value {
    let r = usage::review_starts(v).unwrap();
    assert_eq!(r, usage::reply_starts(&mut serde_json::to_vec(v).unwrap()));
    assert_eq!(r["wire"], usage::review_v2(&v["packet"]).unwrap());
    assert_eq!(r.get("error"), Some(&Value::Null));
    assert_eq!(r["starts"], starts);
    assert_eq!(r["first"], first);
    r
}

#[test]
fn the_candidate_binds_the_full_request_except_for_its_guards() {
    let base = case();
    let intent = &base["packet"]["intent"];
    let key = Some(manifest_id(&candidate(intent)));
    assert_eq!(usage::candidate_id(intent), key);
    let mut other = intent.clone();
    other["guards"]["clock"]["contract"] = digest(&json!("new.contract"));
    assert_ne!(digest(&other), digest(intent));
    assert_eq!(usage::candidate_id(&other), key);
    for (path, value) in [
        ("/run", json!("elsewhere")),
        ("/clock", json!("remote")),
        ("/clock_epoch", json!(6)),
        ("/generation", json!(8)),
        ("/epoch", json!(3)),
        ("/seq", json!(4)),
        ("/membership", Value::Null),
        ("/action", digest(&json!("new.action"))),
        ("/requirements/space/ttl_ns", json!("159")),
    ] {
        let mut v = base.clone();
        let p = &mut v["packet"];
        *p["intent"].pointer_mut(path).unwrap() = value;
        rebind(p);
        let fresh = Some(manifest_id(&candidate(&p["intent"])));
        assert_ne!(fresh, key);
        assert_eq!(usage::candidate_id(&p["intent"]), fresh);
        let r = check(&v, "fail", "fail");
        assert_eq!(r["wire"]["first"]["verdict"], "pass", "{path}");
    }
}

#[test]
fn malformed_installed_guards_cannot_be_projected_into_an_approved_candidate() {
    let base = case();
    for (path, bad) in [
        ("/guards", json!({})),
        ("/guards/authority/mode", json!("invariant")),
        ("/guards/authority/since_ns", json!("11")),
        ("/guards/clock/since_ns", json!("200")),
    ] {
        let mut intent = base["packet"]["intent"].clone();
        *intent.pointer_mut(path).unwrap() = bad;
        assert_eq!(usage::candidate_id(&intent), None, "{path}");
    }
}

#[test]
fn rolling_the_declared_start_and_all_its_proofs_forward_cannot_hide_a_gap() {
    for (t, verdict) in [("13", "pass"), ("14", "pass"), ("15", "fail")] {
        let mut v = case();
        let p = &mut v["packet"];
        p["intent"]["guards"]["clock"]["since_ns"] = json!(t);
        p["first"]["coverage"]["clock"]["from_ns"] = json!(t);
        for c in p["watch"].as_array_mut().unwrap() {
            c["coverage"]["clock"]["from_ns"] = json!(t);
        }
        rebind(p);
        let r = check(&v, verdict, verdict);
        assert_eq!(r["conditions"], json!({"authority":"pass","clock":verdict}));
        assert_eq!(
            r["wire"]["actual"],
            json!({"state":"written","reason":"confirmed"})
        );
        assert_eq!(r["wire"]["first"]["verdict"], "pass");
        for w in r["wire"]["watch"].as_array().unwrap() {
            assert_eq!(w["verdict"], "pass");
        }
    }
}

#[test]
fn authority_starts_exactly_at_acceptance() {
    for (t, expected) in [("9", "fail"), ("10", "pass"), ("11", "fail")] {
        let mut v = case();
        v["starts"]["guards"]["authority"]["required_from_ns"] = json!(t);
        let r = check(&v, expected, expected);
        assert_eq!(r["conditions"]["authority"], expected);
    }
}

#[test]
fn each_guard_requires_a_reference_in_the_same_domain_at_the_time_of_checking() {
    let mut v = case();
    let mut contract = v["starts"].take();
    let r = check(&v, "unknown", "unknown");
    assert_eq!(
        r["conditions"],
        json!({"authority":"unknown","clock":"unknown"})
    );
    contract["guards"]
        .as_object_mut()
        .unwrap()
        .remove("authority");
    v["starts"] = contract;
    let r = check(&v, "unknown", "unknown");
    assert_eq!(
        r["conditions"],
        json!({"authority":"unknown","clock":"pass"})
    );
    v["starts"]["candidate"] = digest(&json!("other.candidate"));
    let r = check(&v, "fail", "fail");
    assert_eq!(r["conditions"], json!({"authority":"fail","clock":"fail"}));
    for (field, value, grade) in [
        ("required_from_ns", Value::Null, "unknown"),
        ("required_from_ns", json!("13"), "fail"),
        ("required_from_ns", json!("50"), "pass"),
        ("required_from_ns", json!("51"), "fail"),
        ("mode", json!("interlock"), "fail"),
    ] {
        let mut trial = case();
        trial["starts"]["guards"]["clock"][field] = value;
        check(&trial, grade, grade);
    }
}

#[test]
fn an_independent_task_record_may_be_shared_but_never_borrowed_from_the_candidate() {
    let base = case();
    let intent = &base["packet"]["intent"];
    let first = &base["packet"]["first"];
    for basis in [
        base["starts"]["candidate"].clone(),
        digest(intent),
        intent["action"].clone(),
        intent["pin"].clone(),
        intent["membership"].clone(),
        intent["plan"].clone(),
        intent["requirements"]["entry"]["mapping"].clone(),
        digest(&intent["guards"]["authority"]),
        intent["guards"]["clock"]["contract"].clone(),
        first["coverage"]["authority"]["seal"].clone(),
        first["coverage"]["clock"]["proof"].clone(),
        first["facts"]["space"]["evidence"].clone(),
    ] {
        let mut v = base.clone();
        v["starts"]["guards"]["authority"]["basis"] = basis;
        let r = check(&v, "fail", "fail");
        assert_eq!(r["conditions"], json!({"authority":"fail","clock":"pass"}));
    }
    let mut shared = base;
    let basis = shared["starts"]["guards"]["authority"]["basis"].clone();
    shared["starts"]["guards"]["clock"]["basis"] = basis.clone();
    // A later watch cannot alter the first review.
    shared["packet"]["watch"][1]["coverage"]["authority"]["proof"] = basis;
    shared["packet"]["watch"][1]["coverage"]["authority"]["intact"] = json!("fail");
    let r = check(&shared, "pass", "pass");
    assert_eq!(r["wire"]["watch"][1]["reason"], "guard_lost");
}

#[test]
fn an_omitted_guard_cannot_be_hidden_by_dropping_its_entire_wire_history() {
    let mut v = case();
    let p = &mut v["packet"];
    p["intent"]["guards"]
        .as_object_mut()
        .unwrap()
        .remove("clock");
    p["first"]["coverage"]
        .as_object_mut()
        .unwrap()
        .remove("clock");
    for c in p["watch"].as_array_mut().unwrap() {
        c["coverage"].as_object_mut().unwrap().remove("clock");
    }
    rebind(p);
    let r = check(&v, "fail", "fail");
    assert_eq!(r["wire"]["actual"]["reason"], "confirmed");
    assert_eq!(r["conditions"]["clock"], "fail");
}

#[test]
fn a_wire_veto_and_a_start_veto_are_independent() {
    for wire in ["pass", "unknown", "fail"] {
        for grade in ["pass", "unknown", "fail"] {
            let mut v = case();
            let clock = &mut v["packet"]["first"]["coverage"]["clock"];
            match wire {
                "unknown" => clock["basis"] = json!("directory"),
                "fail" => clock["intact"] = json!("fail"),
                _ => {}
            }
            let guard = &mut v["starts"]["guards"]["clock"];
            match grade {
                "unknown" => guard["basis"] = Value::Null,
                "fail" => guard["source"] = json!("another.clock"),
                _ => {}
            }
            let merged = match (wire, grade) {
                ("fail", _) | (_, "fail") => "fail",
                ("pass", "pass") => "pass",
                _ => "unknown",
            };
            let result = check(&v, grade, merged);
            assert_eq!(result["wire"]["first"]["verdict"], wire);
            assert_eq!(result["wire"]["actual"]["state"], "written");
        }
    }
}

#[test]
fn malformed_histories_and_ambiguous_start_records_are_rejected() {
    for (path, bad) in [
        ("/packet/intent/use", json!("1")),
        ("/packet/watch/1/coverage/clock/through_ns", json!(90)),
        ("/starts/candidate", json!("abc")),
        ("/starts/guards/authority/mode", json!("directory")),
        ("/starts/guards/clock/required_from_ns", json!("014")),
        (
            "/starts/guards/clock/required_from_ns",
            json!("9223372036854775808"),
        ),
        ("/starts/guards/clock/required_from_ns", json!(14)),
    ] {
        let mut v = case();
        *v.pointer_mut(path).unwrap() = bad;
        assert!(usage::review_starts(&v).is_none(), "{path}");
        assert_eq!(
            usage::reply_starts(&mut serde_json::to_vec(&v).unwrap()),
            json!({"error":"invalid_starts"})
        );
    }
    let text = serde_json::to_string(&case()).unwrap();
    let mut ambiguous = text
        .replacen(
            r#""required_from_ns":"14""#,
            r#""required_from_ns":"1","required_from_\u006es":"14""#,
            1,
        )
        .into_bytes();
    assert_eq!(
        usage::reply_starts(&mut ambiguous),
        json!({"error":"invalid_starts"})
    );
}
