use super::{answer, batch, complete, digest, inquiry, pair, plan, release, review, ticket};
use serde_json::{Value, json};

fn scheduled(n: u32, winner: &str) -> Value {
    let mut p = pair("common");
    p["batch"] = json!(n);
    if winner == "Q1" {
        p["priority"] = json!(["Q1", "Q0"]);
    }
    let mut v = batch(p, 1);
    answer(&mut v, 1, winner);
    release(&mut v, 1, winner);
    v
}

#[test]
fn equal_total_and_even_equal_per_member_counts_can_hide_long_denials() {
    for (ordering, a, b, run) in [
        ("ABABABAB", 4, 4, 1),
        ("AAAABBBB", 4, 4, 4),
        ("AAAAAAAA", 8, 0, 8),
    ] {
        let rounds: Vec<_> = ordering
            .chars()
            .enumerate()
            .map(|(i, w)| scheduled(i as u32 + 1, if w == 'A' { "Q0" } else { "Q1" }))
            .collect();
        let report = inquiry::review_series(&Value::Array(rounds)).unwrap();
        assert_eq!(report["batches"], 8);
        let m = &report["members"];
        for (name, starts) in [("A", a), ("B", b)] {
            assert_eq!(m[name]["requests"], 8);
            for key in ["started", "seen", "unique"] {
                assert_eq!(m[name][key], starts);
            }
            assert_eq!(m[name]["missed"], 8 - starts);
            assert_eq!(m[name]["partial"], 0);
            assert_eq!(
                m[name]["max_unserved_slots"],
                json!((starts < 8).then_some(1))
            );
            assert_eq!(
                m[name]["max_wait"],
                if starts == 0 { Value::Null } else { json!(0) }
            );
        }
        assert_eq!(m["B"]["max_miss_run"], run);
    }
}

#[test]
fn misses_count_requests_but_a_miss_run_counts_whole_batches_for_one_member() {
    let mut rounds = Vec::new();
    for n in 1..=6 {
        let mut p = plan(
            "common",
            &[
                (&format!("first.{n}"), "A", &["A"]),
                ("second", "A", &["A"]),
            ],
        );
        if n == 3 {
            p = plan("common", &[]);
        } // No request breaks the run.
        p["batch"] = json!(n);
        let mut v = batch(p, 1);
        if n == 5 {
            // One start breaks the run even without an answer.
            release(&mut v, 1, &format!("first.{n}"));
        } else {
            v["slots"][0]["acks"] = json!({});
        }
        rounds.push(v);
    }
    let report = inquiry::review_series(&Value::Array(rounds)).unwrap();
    assert_eq!(
        report["members"],
        json!({"A":{
            "requests":10,"started":1,"seen":0,"unique":0,"missed":9,"max_wait":0,"max_miss_run":2,
            "partial":0,"max_unserved_slots":1
        }})
    );
}

#[test]
fn partial_votes_count_for_the_requester_and_misses_retain_the_whole_batch_length() {
    let p = plan(
        "common",
        &[("join", "A", &["B", "C", "D"]), ("wait", "B", &["A", "E"])],
    );
    let mut a = batch(p, 4);
    // B and C wait one slot for D on behalf of A. A votes for B in all four.
    a["slots"][0]["acks"].as_object_mut().unwrap().remove("D");
    for slot in a["slots"].as_array_mut().unwrap() {
        slot["acks"].as_object_mut().unwrap().remove("E");
    }
    release(&mut a, 2, "join");
    let mut p = plan("common", &[("again", "B", &["A"])]);
    p["batch"] = json!(2);
    let mut b = batch(p, 2);
    for slot in b["slots"].as_array_mut().unwrap() {
        slot["acks"] = json!({});
    }
    let report = inquiry::review_series(&json!([a, b])).unwrap();
    assert_eq!(
        report["members"],
        json!({
            "A":{"requests":1,"started":1,"seen":0,"unique":0,"missed":0,"max_wait":1,
                 "max_miss_run":0,"partial":2,"max_unserved_slots":null},
            "B":{"requests":2,"started":0,"seen":0,"unique":0,"missed":2,"max_wait":null,
                 "max_miss_run":2,"partial":4,"max_unserved_slots":4}
        })
    );
}

#[test]
fn continuing_a_history_cannot_skip_batches_change_domain_or_forget_an_old_hold() {
    assert!(inquiry::review_series(&json!([])).is_none());
    let a = complete();
    let b = scheduled(2, "Q1");
    for (key, value) in [
        ("world", json!("physical")),
        ("clock", json!("remote")),
        ("run", json!("other")),
        ("clock_epoch", json!(2)),
        ("batch", json!(1)),
        ("batch", json!(3)),
    ] {
        let mut p = b["plan"].clone();
        p[key] = value;
        assert!(inquiry::review_series(&json!([a, batch(p, 1)])).is_none());
    }
    let mut missing = a;
    missing["slots"][0]["returns"]
        .as_object_mut()
        .unwrap()
        .remove("B");
    assert!(inquiry::review_series(&json!([missing, b])).is_none());
}

#[test]
fn a_hold_survives_replacement_and_can_be_returned_in_an_empty_domain() {
    let mut a = complete();
    let exit = a["slots"][0]["returns"]
        .as_object_mut()
        .unwrap()
        .remove("B")
        .unwrap();
    let old = json!({"B":{"ticket":ticket(&a,1,"Q0"),"pin":a["plan"]["ports"]["B"]}});
    let mut p = pair("common");
    p["batch"] = json!(2);
    p["held"] = old.clone();
    p["ports"]["B"] = digest(&json!("B.incarnation.2"));
    let mut b = batch(p, 1);
    b["slots"][0]["returns"]["B"] = exit.clone();
    b["slots"][0]["returns"]["B"]["pin"] = b["plan"]["ports"]["B"].clone();
    let r = review(&b);
    assert_eq!(r["slots"][0]["held"], old);
    assert_eq!(r["slots"][0]["partial"], json!(["A"]));
    let mut drain = plan("common", &[]);
    drain["held"] = old;
    drain["batch"] = json!(3);
    let mut c = batch(drain, 1);
    c["slots"][0]["returns"]["B"] = exit;
    // Even a previously rejected receipt has already been presented.
    let replay = inquiry::review_series(&json!([a, b, c])).unwrap();
    assert_eq!(replay["held"], c["plan"]["held"]);
    c["slots"][0]["returns"]["B"]["proof"] = digest(&json!("fresh.exit"));
    let cleared = inquiry::review_series(&json!([a, b, c])).unwrap();
    assert_eq!(cleared["held"], json!({}));
}

#[test]
fn a_previous_raw_capture_or_return_receipt_cannot_serve_another_batch() {
    let a = complete();
    let mut b = scheduled(2, "Q1");
    let first = &a["slots"][0];
    let second = &mut b["slots"][0];
    second["answers"]["Q1"]["parts"]["B"]["raw"] =
        first["answers"]["Q0"]["parts"]["A"]["raw"].clone();
    second["returns"]["A"]["proof"] = first["returns"]["B"]["proof"].clone();
    let alone = review(&b);
    assert_eq!(alone["metrics"]["unique"], 1);
    assert_eq!(alone["slots"][0]["held"], json!({}));
    let both = inquiry::review_series(&json!([a, b])).unwrap();
    assert_eq!(both["members"]["A"]["unique"], 1);
    assert_eq!(both["members"]["B"]["started"], 1);
    assert_eq!(both["members"]["B"]["seen"], 0);
    assert_eq!(both["held"]["A"]["ticket"], ticket(&b, 1, "Q1"));
}
