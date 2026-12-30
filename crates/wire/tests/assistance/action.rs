use super::{accepted, bind_action, denied_despite_use, digest, example, invalid, review};
use serde_json::{Value, json};

fn old_evidence(v: &Value) -> [Value; 9] {
    [
        v["read"]["remote"]["raw"].clone(),
        v["read"]["local"]["raw"].clone(),
        v["read"]["proof"].clone(),
        digest(&v["read"]["remote"]),
        digest(&v["read"]["local"]),
        digest(&v["read"]),
        digest(&v["request"]),
        v["custody"]["segments"][0]["proof"].clone(),
        digest(&v["custody"]),
    ]
}

#[test]
fn an_original_sample_window_cannot_cross_into_the_new_delegation() {
    for source in ["remote", "local"] {
        let mut v = example();
        let input = v["read"][source].clone();
        let fact = &mut v["action"]["first"]["facts"]["station"];
        fact["lower_ns"] = input["lower_ns"].clone();
        fact["upper_ns"] = input["upper_ns"].clone();
        fact["evidence"] = input["raw"].clone();
        let r = review(&v);
        assert_eq!(r["action"]["first"]["reason"], "unavailable");
        assert_eq!(r["action"]["actual"]["reason"], "denied");
        assert_ne!(r["admission"], "pass");
        assert_ne!(r["outcome"], "pass");
    }
}

#[test]
fn all_first_check_facts_need_new_observations_even_when_the_timestamps_look_new() {
    let base = example();
    for name in ["station", "extra.entry"] {
        let mut v = base.clone();
        if name != "station" {
            let intent = &mut v["action"]["intent"];
            intent["requirements"][name] = intent["requirements"]["station"].clone();
            intent["requirements"][name]["phase"] = json!("entry");
            let facts = &mut v["action"]["first"]["facts"];
            facts[name] = facts["station"].clone();
            facts[name]["evidence"] = digest(&json!("new.entry"));
            bind_action(&mut v);
            accepted(&v);
        }
        for old in old_evidence(&base) {
            v["action"]["first"]["facts"][name]["evidence"] = old;
            denied_despite_use(&v);
        }
    }
}

#[test]
fn the_use_record_must_describe_this_order_consumer_run_and_clock() {
    for (key, replacement) in [
        ("run", json!("another.run")),
        ("task", json!("other.order")),
        ("member", json!("car.D")),
        ("clock", json!("other.clock")),
        ("clock_epoch", json!(6)),
    ] {
        let mut v = example();
        v["action"]["intent"][key] = replacement;
        bind_action(&mut v);
        denied_despite_use(&v);
    }
    let mut v = example();
    let early = "299999999";
    v["action"]["intent"]["accepted_ns"] = json!(early);
    v["action"]["intent"]["guards"]["authority"]["since_ns"] = json!(early);
    v["action"]["first"]["coverage"]["authority"]["from_ns"] = json!(early);
    bind_action(&mut v);
    denied_despite_use(&v);
}

#[test]
fn the_read_and_borrowed_route_identities_cannot_stand_in_for_the_action() {
    for field in ["pin", "membership"] {
        for old in ["read_pin", "route"] {
            let mut v = example();
            v["action"]["intent"][field] = v["request"][old].clone();
            bind_action(&mut v);
            denied_despite_use(&v);
        }
    }
    let mut v = example();
    v["action"]["intent"]["resource"] = v["request"]["channel"].clone();
    bind_action(&mut v);
    denied_despite_use(&v);
}

pub(super) fn append_watch(v: &mut Value, at: &str) {
    let action = &mut v["action"];
    let mut watch = action["first"].clone();
    watch["at_ns"] = json!(at);
    watch["bound_ns"] = json!("0");
    for (name, coverage) in watch["coverage"].as_object_mut().unwrap() {
        coverage["through_ns"] = json!(at);
        coverage["proof"] = digest(&json!([name, at]));
    }
    action["watch"].as_array_mut().unwrap().push(watch);
}

#[test]
fn empty_installations_are_invalid_while_empty_checks_report_missing_evidence() {
    for (installed, observed, reason) in [
        ("guards", "coverage", "guard_missing"),
        ("requirements", "facts", "missing"),
    ] {
        let mut v = example();
        v["action"]["first"][observed] = json!({});
        let r = review(&v);
        assert_eq!(r["action"]["first"]["reason"], reason);
        assert_eq!(r["action"]["actual"]["reason"], "denied");
        assert_eq!(r["admission"], "unknown");
        v["action"]["intent"][installed] = json!({});
        bind_action(&mut v);
        invalid(&v);

        let mut v = example();
        append_watch(&mut v, "312000000");
        v["action"]["watch"][0][observed] = json!({});
        let r = review(&v);
        assert_eq!(r["action"]["watch"][0]["reason"], reason);
        assert_eq!(r["admission"], "pass");
        assert_eq!(r["outcome"], "unknown");
        v["action"]["watch"][0][observed] = Value::Null;
        invalid(&v);
    }
}

#[test]
fn first_check_rejects_a_proof_for_another_guard_or_a_measurement() {
    let mut v = example();
    let guards = &mut v["action"]["intent"]["guards"];
    guards["other"] = guards["authority"].clone();
    guards["other"]["source"] = json!("second.monitor");
    let coverage = &mut v["action"]["first"]["coverage"];
    coverage["other"] = coverage["authority"].clone();
    coverage["other"]["proof"] = digest(&json!("fresh.proof"));
    bind_action(&mut v);
    accepted(&v);
    for guard in ["authority", "custody"] {
        let mut alias = v.clone();
        let coverage = &mut alias["action"]["first"]["coverage"];
        coverage["authority"]["proof"] = coverage[guard]["seal"].clone();
        assert_eq!(denied_despite_use(&alias)["admission"], "fail");
    }
    for path in ["/coverage/authority/proof", "/facts/station/evidence"] {
        let first = &mut v["action"]["first"];
        first["coverage"]["other"]["proof"] = first.pointer(path).unwrap().clone();
        assert_eq!(denied_despite_use(&v)["admission"], "fail");
    }
}

fn with_new_sample() -> Value {
    let mut v = example();
    append_watch(&mut v, "312000000");
    let fact = &mut v["action"]["watch"][0]["facts"]["station"];
    fact["sample"] = json!(2);
    fact["lower_ns"] = json!("309000000");
    fact["upper_ns"] = json!("309000000");
    fact["arrived_ns"] = json!("310000000");
    fact["evidence"] = digest(&json!("fresh.sample"));
    accepted(&v);
    v
}

#[test]
fn guards_and_facts_keep_their_purposes_in_both_directions_across_checks() {
    for (target, source) in [
        ("/coverage/authority/proof", "/first/facts/station/evidence"),
        ("/coverage/custody/proof", "/watch/0/facts/station/evidence"),
        ("/facts/station/evidence", "/first/coverage/authority/proof"),
    ] {
        let mut v = with_new_sample();
        let old = v["action"].pointer(source).unwrap().clone();
        *v["action"]["watch"][0].pointer_mut(target).unwrap() = old;
        let r = review(&v);
        assert_eq!(r["action"]["watch"][0]["verdict"], "pass");
        assert_eq!(r["admission"], "pass");
        assert_ne!(r["outcome"], "pass", "{source} -> {target}");
    }
}

#[test]
fn reusing_an_original_during_watch_blocks_outcome_without_rewriting_admission() {
    let mut v = with_new_sample();
    for old in old_evidence(&v) {
        v["action"]["watch"][0]["facts"]["station"]["evidence"] = old;
        let r = review(&v);
        assert_eq!(r["action"]["watch"][0]["verdict"], "pass");
        assert_eq!(r["admission"], "pass");
        assert_ne!(r["outcome"], "pass");
    }
}

#[test]
fn only_the_first_custody_guard_can_reference_the_pre_action_archive() {
    let mut base = example();
    append_watch(&mut base, "312000000");
    accepted(&base);
    for path in [
        "/watch/0/coverage/authority/proof",
        "/watch/0/coverage/custody/proof",
        "/actual/proof",
    ] {
        for old in old_evidence(&base) {
            let mut v = base.clone();
            *v["action"].pointer_mut(path).unwrap() = old;
            let r = review(&v);
            assert_eq!(r["action"]["actual"]["reason"], "confirmed");
            assert_eq!(r["action"]["watch"][0]["verdict"], "pass");
            assert_eq!(r["admission"], "pass");
            assert_ne!(r["outcome"], "pass", "{path} {r}");
        }
    }
}

#[test]
fn extending_a_guard_interval_requires_a_new_proof_even_one_nanosecond_later() {
    let mut base = example();
    append_watch(&mut base, "312000000");
    // Unchanged control samples and a byte-identical repeat at the same
    // instant remain valid. Only the extended claim needs another proof.
    let mut replay = base.clone();
    append_watch(&mut replay, "312000000");
    accepted(&replay);
    append_watch(&mut base, "312000001");
    accepted(&base);
    for guard in ["authority", "custody"] {
        let mut v = base.clone();
        let watch = &mut v["action"]["watch"];
        watch[1]["coverage"][guard]["proof"] = watch[0]["coverage"][guard]["proof"].clone();
        let r = review(&v);
        assert_eq!(r["action"]["watch"][1]["verdict"], "pass");
        assert_eq!(r["admission"], "pass");
        assert_ne!(r["outcome"], "pass", "{guard} {r}");
    }
}

#[test]
fn a_watch_recorded_after_the_claimed_outcome_cannot_retroactively_support_it() {
    let mut v = example();
    v["outcome"]["sampled_ns"] = json!("313000000");
    append_watch(&mut v, "313000000");
    accepted(&v);
    append_watch(&mut v, "313000001");
    let r = review(&v);
    assert_eq!(r["action"]["watch"][1]["verdict"], "pass");
    assert_eq!(r["admission"], "pass");
    assert_eq!(r["outcome"], "unknown");
}

#[test]
fn recovery_after_a_negative_watch_does_not_authorize_the_order() {
    let mut v = example();
    append_watch(&mut v, "312000000");
    append_watch(&mut v, "313000000");
    accepted(&v);
    v["action"]["watch"][0]["coverage"]["authority"]["intact"] = json!("fail");
    let result = review(&v);
    assert_eq!(result["action"]["watch"][0]["reason"], "guard_lost");
    assert_eq!(result["action"]["watch"][1]["reason"], "inactive");
    assert_eq!(result["action"]["actual"]["reason"], "confirmed");
    assert_eq!(result["admission"], "pass");
    assert_ne!(result["outcome"], "pass");
}

#[test]
fn the_last_supervision_deadline_must_strictly_cover_the_actual_action_tick() {
    // First at 310ms, actual at 311ms and tick 2ms. The independent outcome
    // does not have to be measured at this tick, but the action must be covered.
    for interval in ["2999999", "3000000", "3000001"] {
        let mut v = example();
        v["action"]["intent"]["watch_ns"] = json!(interval);
        bind_action(&mut v);
        let result = review(&v);
        assert_eq!(result["action"]["actual"]["reason"], "confirmed");
        assert_eq!(result["admission"], "pass");
        assert_eq!(result["outcome"] == "pass", interval == "3000001");
        append_watch(&mut v, "312000000");
        accepted(&v);
    }
}

#[test]
fn outcome_requires_its_own_binding_proof_and_post_action_sample() {
    let mut v = example();
    v["outcome"]["sampled_ns"] = json!("313000000");
    accepted(&v);
    for (key, value) in [
        ("sampled_ns", json!("312999999")),
        ("request", digest(&json!("other.request"))),
        ("intent", digest(&json!("other.intent"))),
        ("proof", Value::Null),
        ("proof", v["read"]["proof"].clone()),
        ("proof", v["action"]["actual"]["proof"].clone()),
        ("proof", digest(&v["action"])),
        ("proof", digest(&v["action"]["actual"])),
    ] {
        let mut other = v.clone();
        other["outcome"][key] = value;
        let result = review(&other);
        assert_eq!(result["admission"], "pass");
        assert_ne!(result["outcome"], "pass", "{key}: {result}");
        assert_eq!(result["channel"], "released");
    }
}

#[test]
fn intent_credentials_do_not_measure_the_result_of_the_order() {
    let mut v = example();
    for path in [
        "/pin",
        "/plan",
        "/membership",
        "/action",
        "/requirements/station/mapping",
        "/guards/authority/contract",
        "/guards/custody/contract",
    ] {
        v["outcome"]["proof"] = v["action"]["intent"].pointer(path).unwrap().clone();
        let r = review(&v);
        assert_eq!(r["admission"], "pass");
        assert_ne!(r["outcome"], "pass", "{path}");
    }
}

#[test]
fn a_write_after_veto_is_kept_when_reporting_a_denied_first_check() {
    let mut v = example();
    v["action"]["first"]["authority"] = json!("fail");
    let result = review(&v);
    assert_eq!(result["action"]["first"]["reason"], "revoked");
    assert_eq!(
        result["action"]["actual"],
        json!({"state":"written", "reason":"denied"})
    );
    assert_eq!(result["admission"], "fail");
    assert_ne!(result["outcome"], "pass");
}
