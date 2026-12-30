use super::{
    answer, batch, complete, digest, inquiry, invalid, pair, plan, release, review, ticket,
};
use serde_json::{Value, json};

fn expect(v: &Value, seen: &str, unique: &str) {
    let r = review(v);
    assert_eq!(
        r["questions"]["Q0"],
        json!({"slot":1,"seen":seen,"unique":unique})
    );
}

#[test]
fn indistinguishable_codes_require_an_independent_exclusion_observation() {
    let mut v = complete();
    let unique = v["slots"][0]["answers"]["Q0"]["unique"].take();
    // The scoring label stays outside the wire input. A duplicate tag can
    // produce precisely the same captures as the intended tray.
    let line = serde_json::to_vec(&v).unwrap();
    for tray in ["tray.Q0", "copy.with.same.code"] {
        let r = inquiry::reply(&mut line.clone());
        assert_eq!(r["questions"]["Q0"]["seen"], "pass");
        assert_eq!(r["questions"]["Q0"]["unique"], "unknown", "{tray}");
    }
    v["slots"][0]["answers"]["Q0"]["unique"] = unique;
    expect(&v, "pass", "pass");
    for (field, value, verdict) in [
        ("ticket", digest(&json!("old")), "fail"),
        ("occupancy", digest(&json!("other.tray")), "fail"),
        ("source", json!("eye.A"), "fail"),
        ("state", json!("fail"), "fail"),
        ("at_ns", json!("270500001"), "unknown"),
        ("proof", Value::Null, "unknown"),
        (
            "proof",
            v["slots"][0]["answers"]["Q0"]["parts"]["A"]["raw"].clone(),
            "fail",
        ),
        (
            "proof",
            v["slots"][0]["answers"]["Q0"]["custody"][0]["proof"].clone(),
            "fail",
        ),
    ] {
        let mut other = v.clone();
        other["slots"][0]["answers"]["Q0"]["unique"][field] = value;
        expect(&other, "pass", verdict);
    }
}

#[test]
fn one_source_cannot_fill_the_others_role_and_a_conflict_overrides_missing_support() {
    let mut v = complete();
    v["slots"][0]["answers"]["Q0"]["parts"]["A"]["support"] = json!(["role.A", "role.B"]);
    expect(&v, "pass", "pass");
    v["slots"][0]["answers"]["Q0"]["parts"]["B"]["support"] = json!([]);
    expect(&v, "unknown", "unknown");
    let parts = &v["slots"][0]["answers"]["Q0"]["parts"];
    for (field, value) in [
        ("raw", parts["B"]["raw"].clone()),
        ("state", json!("fail")),
        ("source", json!("eye.B")),
        ("ticket", ticket(&v, 2, "Q0")),
    ] {
        let mut wrong = v.clone();
        wrong["slots"][0]["answers"]["Q0"]["parts"]["A"][field] = value;
        expect(&wrong, "fail", "unknown");
    }
    let mut extra = v.clone();
    extra["slots"][0]["answers"]["Q0"]["parts"]["C"] = parts["A"].clone();
    invalid(&extra);
}

#[test]
fn the_budget_must_fit_both_deadlines_even_if_the_check_actually_finished_early() {
    for (field, equality) in [("until_ns", 272_000_000), ("ttl_ns", 234_000_000)] {
        for delta in [-1, 0, 1] {
            let mut p = pair("common");
            p["questions"]["Q0"][field] = json!((equality + delta).to_string());
            let mut v = batch(p, 1);
            answer(&mut v, 1, "Q0");
            let grade = if delta == 1 { "pass" } else { "unknown" };
            expect(&v, grade, grade);
        }
    }
    let mut v = complete();
    v["slots"][0]["answers"]["Q0"]["bound_ns"] = Value::Null;
    expect(&v, "unknown", "unknown");
}

#[test]
fn joint_custody_is_closed_gap_free_and_bound_to_the_earliest_capture() {
    let base = complete();
    let first = &base["slots"][0]["answers"]["Q0"]["custody"][0];
    for (path, value, seen) in [
        ("/0/from_ns", json!("58000000"), "unknown"),
        ("/1/from_ns", json!("199999999"), "pass"),
        ("/1/from_ns", json!("200000001"), "unknown"),
        ("/1/through_ns", json!("270500001"), "unknown"),
        ("/0/state", json!("fail"), "fail"),
        ("/0/proof", Value::Null, "unknown"),
        ("/1/proof", first["proof"].clone(), "fail"),
        ("/0/source", json!("audit"), "fail"),
        ("/0/ticket", ticket(&base, 2, "Q0"), "fail"),
    ] {
        let mut v = base.clone();
        *v["slots"][0]["answers"]["Q0"]["custody"]
            .pointer_mut(path)
            .unwrap() = value;
        expect(&v, seen, if seen == "pass" { "pass" } else { "unknown" });
    }
}

#[test]
fn two_simultaneous_claims_of_one_original_both_fail_and_later_reuse_only_blocks_the_later_claim() {
    let mut together = batch(
        plan("common", &[("Q0", "A", &["A"]), ("Q1", "B", &["B"])]),
        1,
    );
    answer(&mut together, 1, "Q0");
    answer(&mut together, 1, "Q1");
    let mut apart = batch(pair("common"), 2);
    answer(&mut apart, 1, "Q0");
    release(&mut apart, 1, "Q0");
    answer(&mut apart, 2, "Q1");
    for (base, index, earlier) in [(&together, 0, "fail"), (&apart, 1, "pass")] {
        for (path, other) in [
            ("/parts/A/raw", "/parts/B/raw"),
            ("/custody/0/proof", "/custody/1/proof"),
        ] {
            let mut v = base.clone();
            let original = v["slots"][0]["answers"]["Q0"]
                .pointer(path)
                .unwrap()
                .clone();
            *v["slots"][index]["answers"]["Q1"]
                .pointer_mut(other)
                .unwrap() = original;
            let r = review(&v);
            assert_eq!(r["questions"]["Q0"]["seen"], earlier);
            assert_eq!(r["questions"]["Q1"]["seen"], "fail");
        }
    }
}

#[test]
fn each_return_requires_its_own_ticket_current_hold_and_independent_proof() {
    let base = complete();
    let slot = &base["slots"][0];
    for (field, value) in [
        ("pin", base["plan"]["ports"]["B"].clone()),
        ("ticket", ticket(&base, 2, "Q0")),
        ("state", json!("unknown")),
        ("proof", Value::Null),
        ("proof", digest(&base["plan"])),
        ("proof", slot["acks"]["B"].clone()),
        ("proof", slot["answers"]["Q0"]["unique"]["proof"].clone()),
        (
            "proof",
            base["plan"]["questions"]["Q0"]["occupancy"].clone(),
        ),
    ] {
        let mut v = base.clone();
        v["slots"][0]["returns"]["A"][field] = value;
        let r = review(&v);
        assert_eq!(r["slots"][0]["released"], json!(["B"]));
        assert_eq!(r["slots"][0]["held"]["A"]["ticket"], ticket(&v, 1, "Q0"));
        assert_eq!(r["metrics"]["unique"], 1);
    }
    let mut both = base.clone();
    both["slots"][0]["returns"]["A"]["proof"] = slot["returns"]["B"]["proof"].clone();
    assert_eq!(review(&both)["slots"][0]["released"], json!([]));
}

#[test]
fn neither_an_omitted_ack_nor_a_stale_one_proves_exit_at_another_owner() {
    let mut base = batch(plan("common", &[("L", "A", &["A"]), ("R", "B", &["B"])]), 2);
    release(&mut base, 1, "L");
    let stale = base["slots"][1]["acks"]["B"].clone();
    let expected = base["slots"][0]["acks"]
        .as_object_mut()
        .unwrap()
        .remove("B")
        .unwrap();
    for proof in [expected, stale.clone()] {
        let mut v = base.clone();
        if proof == stale {
            v["slots"][0]["acks"]["B"] = stale.clone();
        }
        v["slots"][0]["returns"]["A"]["proof"] = proof;
        let r = review(&v);
        assert_eq!(r["slots"][0]["released"], json!([]));
        assert_eq!(r["slots"][1]["held"]["A"]["ticket"], ticket(&v, 1, "L"));
    }
}

#[test]
fn even_a_rejected_binding_is_not_an_independent_exit_proof() {
    for path in [
        "/answers/Q0/ticket",
        "/answers/Q0/parts/B/ticket",
        "/answers/Q0/custody/1/ticket",
        "/answers/Q0/custody/1/occupancy",
        "/answers/Q0/unique/ticket",
        "/answers/Q0/unique/occupancy",
        "/returns/B/ticket",
        "/returns/B/pin",
    ] {
        let mut v = complete();
        let wrong = digest(&json!(["obsolete", path]));
        let slot = &mut v["slots"][0];
        *slot.pointer_mut(path).unwrap() = wrong.clone();
        slot["returns"]["A"]["proof"] = wrong;
        let r = review(&v);
        assert_eq!(
            r["slots"][0]["held"]["A"]["ticket"],
            ticket(&v, 1, "Q0"),
            "{path}"
        );
    }
}
