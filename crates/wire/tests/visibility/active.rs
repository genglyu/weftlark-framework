//! A helper's report, a route commitment, release and local recovery are
//! separate facts. All evidence here is synthetic.
use super::digest;
use serde_json::{Value, json};
use weftlark::{
    Grade,
    visibility::{Order, Passage},
};
use weftlark_wire::visibility::{reply, review};

#[test]
fn a_passage_finishes_once_and_never_reopens_for_another_order() {
    let mut route = Passage::new();
    let (first, chosen, stop, other) = ([1; 32], [2; 32], [3; 32], [4; 32]);
    assert!(route.may_ask_next());
    assert!(!route.held());
    assert!(route.record(first, Order::Declined));
    assert!(!route.stop(first, stop, Grade::Pass));
    assert!(route.may_ask_next());
    assert!(route.record(chosen, Order::Claimed));
    assert!(!route.may_ask_next());
    assert!(!route.record(other, Order::Claimed));
    assert!(!route.exit(stop, Grade::Pass));
    assert!(!route.stop(first, stop, Grade::Pass));
    assert!(!route.stop(chosen, chosen, Grade::Pass));
    for grade in [Grade::Fail, Grade::Unknown] {
        assert!(!route.stop(chosen, stop, grade));
    }
    assert!(route.stop(chosen, stop, Grade::Pass));
    assert!(!route.stop(chosen, other, Grade::Pass));
    assert!(!route.exit(other, Grade::Pass));
    for grade in [Grade::Fail, Grade::Unknown] {
        assert!(!route.exit(stop, grade));
    }
    assert!(route.held());
    assert!(route.exit(stop, Grade::Pass));
    assert!(!route.held());
    assert!(!route.may_ask_next());
    assert!(!route.exit(stop, Grade::Pass));
    assert!(!route.record(other, Order::Claimed));
}

#[test]
fn uncertainty_reserves_the_route_even_after_a_stop_or_exit_is_reported() {
    let mut route = Passage::default();
    assert!(route.record([1; 32], Order::Unknown));
    assert!(!route.may_ask_next());
    assert!(!route.stop([1; 32], [2; 32], Grade::Pass));
    assert!(!route.exit([2; 32], Grade::Pass));
    assert!(!route.record([3; 32], Order::Declined));
    assert!(route.held());
}

fn event(source: &str, name: &str, at: u64) -> Value {
    json!({"source":source,"at_ns":at.to_string(),"proof":digest(&json!(name)),"state":"pass"})
}

fn attempt(helper: &str, status: &str, at: u64) -> Value {
    let proof = |stage: &str| digest(&json!([helper, stage]));
    let pin = digest(&json!(["port", helper]));
    json!({
        "helper":helper,
        "fact":{"pin":pin,"at_ns":at.to_string(),"until_ns":"180","proof":proof("seen"),"state":"pass"},
        "suggestion":{"at_ns":(at+1).to_string(),"until_ns":"170","proof":proof("suggest"),"state":"pass"},
        "order":{"pin":pin,"at_ns":(at+2).to_string(),"proof":proof("job"),"status":status}
    })
}

fn case() -> Value {
    let mut own = event("local", "recover", 150);
    let sample = |tag: &str| json!({"raw":digest(&json!(tag)),"lower_ns":"141","upper_ns":"149","state":"pass"});
    own["observations"] = json!({"beam":sample("beam"),"qr":sample("qr")});
    let mut v = json!({
        "request":{"world":"simulation","run":"plant","job":"restore","clock":"sim","clock_epoch":4,
            "requester":"local","route":"corridor","verifier":"gate","loss":digest(&json!("loss")),
            "opened_ns":"100","until_ns":"200","needs":["beam","qr"],
            "helpers":{"D":digest(&json!(["port","D"])),"E":digest(&json!(["port","E"]))}},
        "attempts":[attempt("D","declined",110),attempt("E","claimed",120)],
        "stop":event("gate","stopped",130),"exit":event("gate","cleared",140),"recheck":own
    });
    link(&mut v);
    v
}

pub(super) fn link(v: &mut Value) {
    let request = digest(&v["request"]);
    for a in v["attempts"].as_array_mut().unwrap() {
        a["fact"]["on"] = request.clone();
        a["suggestion"]["on"] = digest(&a["fact"]);
        a["order"]["on"] = digest(&a["suggestion"]);
    }
    let last = v["attempts"].as_array().unwrap().last().unwrap();
    v["stop"]["on"] = digest(&last["order"]);
    v["exit"]["on"] = digest(&v["stop"]);
    v["recheck"]["on"] = digest(&v["exit"]);
}

fn read(v: &Value) -> Value {
    let r = review(v).unwrap();
    assert_eq!(r, reply(&mut serde_json::to_vec(v).unwrap()));
    r
}

fn invalid(v: &Value) {
    assert!(review(v).is_none());
    assert_eq!(
        reply(&mut serde_json::to_vec(v).unwrap()),
        json!({"error":"invalid_visibility"})
    );
}

#[test]
fn the_report_and_suggestion_never_occupy_the_route() {
    let mut v = case();
    assert_eq!(
        read(&v),
        json!({
            "error":null,"holder":"E","held":false,"stopped":"pass","exit":"pass","own":"pass","recovered":"pass",
            "attempts":[{"fact":"pass","suggestion":"pass","order":"declined"},
                        {"fact":"pass","suggestion":"pass","order":"claimed"}]
        })
    );
    for field in ["recheck", "exit", "stop"] {
        v[field] = Value::Null;
        let r = read(&v);
        assert_eq!(r["holder"], "E");
        assert_eq!(r["held"], field != "recheck");
        assert_eq!(r["recovered"], "unknown");
    }
    v["attempts"][1]["order"] = Value::Null;
    let r = read(&v);
    assert_eq!(r["holder"], Value::Null);
    assert_eq!(r["held"], false);
    assert_eq!(r["attempts"][1]["suggestion"], "pass");
    assert_eq!(r["attempts"][1]["order"], "none");
}

#[test]
fn an_unproved_decline_cannot_pass_the_route_to_the_next_helper() {
    for (path, bad) in [
        ("/fact/state", json!("unknown")),
        ("/suggestion/proof", Value::Null),
        ("/order/proof", Value::Null),
        ("/order/status", json!("unknown")),
        ("/order/at_ns", json!("170")),
        ("/order/pin", digest(&json!("stale"))),
    ] {
        let mut v = case();
        *v["attempts"][0].pointer_mut(path).unwrap() = bad;
        link(&mut v);
        invalid(&v);
        v["attempts"].as_array_mut().unwrap().pop();
        link(&mut v);
        let r = read(&v);
        assert_eq!(r["attempts"][0]["order"], "unknown");
        assert_eq!(r["holder"], "D");
        assert_eq!(r["held"], true);
        assert_ne!(r["exit"], "pass");
    }
}

#[test]
fn recovery_expiry_cannot_prevent_a_late_independent_exit() {
    let mut v = case();
    v["stop"]["at_ns"] = json!("200");
    v["exit"]["at_ns"] = json!("210");
    v["recheck"]["at_ns"] = json!("220");
    for sample in v["recheck"]["observations"]
        .as_object_mut()
        .unwrap()
        .values_mut()
    {
        sample["lower_ns"] = json!("211");
        sample["upper_ns"] = json!("219");
    }
    link(&mut v);
    let r = read(&v);
    assert_eq!(r["exit"], "pass");
    assert_eq!(r["held"], false);
    assert_eq!(r["own"], "fail");
    assert_eq!(r["recovered"], "fail");
}

#[test]
fn each_local_sample_must_follow_exit_and_be_available_before_recovery() {
    for (field, at, grade) in [
        ("lower_ns", "139", "fail"),
        ("lower_ns", "140", "fail"),
        ("lower_ns", "141", "pass"),
        ("upper_ns", "150", "pass"),
        ("upper_ns", "151", "fail"),
    ] {
        let mut v = case();
        v["recheck"]["observations"]["qr"][field] = json!(at);
        let r = read(&v);
        assert_eq!(r["own"], grade);
        assert_eq!(r["recovered"], grade);
        assert_eq!(r["held"], false);
    }
    let mut v = case();
    v["recheck"]["observations"]
        .as_object_mut()
        .unwrap()
        .remove("qr");
    assert_eq!(read(&v)["own"], "unknown");
    v["recheck"]["observations"]["beam"]["state"] = json!("fail");
    assert_eq!(read(&v)["own"], "fail");
}

#[test]
fn invalid_digests_do_not_erase_the_first_owner_or_revive_its_route() {
    let base = case();
    for path in ["/stop/on", "/stop/proof", "/exit/on", "/exit/proof"] {
        let mut v = base.clone();
        *v.pointer_mut(path).unwrap() = base["attempts"][0]["fact"]["proof"].clone();
        let r = read(&v);
        assert_eq!(r["holder"], "E");
        assert_eq!(r["held"], true);
        assert_eq!(r["exit"], "fail");
    }
    for value in [
        base["request"]["loss"].clone(),
        base["request"]["helpers"]["D"].clone(),
        digest(&base["attempts"][0]["suggestion"]),
        base["attempts"][1]["order"]["proof"].clone(),
        base["recheck"]["observations"]["beam"]["raw"].clone(),
    ] {
        let mut v = base.clone();
        v["recheck"]["observations"]["qr"]["raw"] = value;
        let r = read(&v);
        assert_eq!(r["own"], "fail");
        assert_eq!(r["held"], false);
    }
    let mut v = base;
    v["recheck"]["proof"] = v["recheck"]["observations"]["qr"]["raw"].clone();
    let r = read(&v);
    assert_eq!(r["own"], "pass");
    assert_eq!(r["recovered"], "fail");
    assert_eq!(r["held"], false);
}

#[test]
fn a_rejected_helper_pin_cannot_prove_a_later_release_or_recovery() {
    let stale = digest(&json!("old.helper.pin"));
    for (target, held, own) in [
        ("/stop/proof", true, "fail"),
        ("/exit/proof", true, "fail"),
        ("/recheck/observations/qr/raw", false, "fail"),
        ("/recheck/proof", false, "pass"),
    ] {
        let mut v = case();
        let first = &mut v["attempts"][0];
        first["fact"]["pin"] = stale.clone();
        first["suggestion"] = Value::Null;
        first["order"] = Value::Null;
        *v.pointer_mut(target).unwrap() = stale.clone();
        v["exit"]["on"] = digest(&v["stop"]);
        v["recheck"]["on"] = digest(&v["exit"]);
        let r = read(&v);
        assert_eq!(r["attempts"][0]["fact"], "fail");
        assert_eq!(r["holder"], "E");
        assert_eq!(r["held"], held, "{target}");
        assert_eq!(r["own"], own);
        assert_eq!(r["recovered"], "fail");
    }
}

#[test]
fn a_reply_before_the_previous_attempt_cannot_be_retimed_by_its_later_stages() {
    let mut v = case();
    v["attempts"][1]["fact"]["at_ns"] = json!("111");
    link(&mut v);
    let r = read(&v);
    assert_eq!(
        r["attempts"][1],
        json!({"fact":"fail","suggestion":"fail","order":"unknown"})
    );
    assert_eq!(r["held"], true);
}
