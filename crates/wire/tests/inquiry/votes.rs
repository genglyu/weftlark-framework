use super::{answer, batch, digest, invalid, pair, plan, release, review, ticket};
use serde_json::json;
use weftlark::inquiry::{Demand, Policy, allocate, ring_rank};

#[test]
fn rotation_has_no_wraparound_or_rank_collision_near_usize_max() {
    for n in [1, 2, 3, 7, 128, usize::MAX - 1, usize::MAX] {
        for origin in [0, n / 2, n - 1] {
            for i in [0, n / 2, n - 1] {
                let d = ((i as u128 + n as u128 - origin as u128) % n as u128) as usize;
                assert_eq!(ring_rank(n, origin, i), Some((d % 2 == 1, d)));
            }
        }
        assert_eq!(ring_rank(n, n, 0), None);
        assert_eq!(ring_rank(n, 0, n), None);
    }
    assert_eq!(ring_rank(0, 0, 0), None);
}

#[test]
fn direct_allocation_respects_explicit_order_and_an_incomplete_ready_set() {
    let d = |question, member, ports: &[u8]| Demand {
        question,
        member,
        ports: ports.iter().copied().collect(),
    };
    let q = [d(20, 1, &[1, 2]), d(10, 2, &[1, 2]), d(30, 3, &[3])];
    let common = allocate(Policy::Common, &q, &[1, 2, 3].into()).unwrap();
    assert_eq!(common.started, [20, 30].into());
    let local = allocate(Policy::LocalFirst, &q, &[1, 2, 3].into()).unwrap();
    assert_eq!(local.votes, [(1, 20), (2, 10), (3, 30)].into());
    assert_eq!(local.started, [30].into());
    let missing = allocate(Policy::Common, q.iter().rev(), &[1, 3].into()).unwrap();
    assert_eq!(missing.votes, [(1, 10), (3, 30)].into());
    assert_eq!(missing.partial, [1].into());
    assert!(
        allocate(Policy::Common, &q[..0], &Default::default())
            .unwrap()
            .votes
            .is_empty()
    );
    assert!(allocate(Policy::Common, [&q[0], &q[0]], &Default::default()).is_none());
    assert!(allocate(Policy::Common, &[d(1, 1, &[])], &Default::default()).is_none());
}

#[test]
fn identical_rank_aligns_competing_requests_but_local_first_can_deadlock() {
    let split = review(&batch(pair("local"), 4));
    for slot in split["slots"].as_array().unwrap() {
        assert_eq!(slot["votes"], json!({"A":"Q0", "B":"Q1"}));
        assert_eq!(slot["partial"], json!(["A", "B"]));
        assert_eq!(slot["started"], json!({}));
        assert_eq!(slot["held"], json!({}));
    }
    assert_eq!(split["metrics"]["partial"], 8);
    assert_eq!(split["metrics"]["misses"], json!({"A":1, "B":1}));
    assert_eq!(split["metrics"].get("max_wait"), Some(&json!(null)));
    let mut v = batch(pair("common"), 4);
    release(&mut v, 1, "Q0");
    release(&mut v, 2, "Q1");
    let result = review(&v);
    assert_eq!(result["metrics"]["started"], 2);
    assert_eq!(result["metrics"]["seen"], 0);
    assert_eq!(result["metrics"]["max_wait"], 1);
    assert_eq!(result["metrics"]["misses"], json!({"A":0,"B":0}));
    for s in [2, 3] {
        assert_eq!(result["slots"][s]["votes"], json!({}));
    }
}

#[test]
fn votes_expire_at_each_slot_and_answers_cannot_be_sent_early_or_replayed() {
    let mut v = batch(pair("common"), 4);
    v["slots"][0]["acks"].as_object_mut().unwrap().remove("B");
    v["slots"][1]["acks"].as_object_mut().unwrap().remove("A");
    answer(&mut v, 3, "Q0");
    release(&mut v, 3, "Q0");
    let r = review(&v);
    assert_eq!(r["slots"][0]["partial"], json!(["A"]));
    assert_eq!(r["slots"][1]["partial"], json!(["B"]));
    assert_eq!(r["questions"]["Q0"]["slot"], 3);
    assert_eq!(r["questions"]["Q1"]["slot"], 4);
    assert_eq!(r["metrics"]["max_wait"], 3);
    for s in [0, 1, 3] {
        let mut wrong = v.clone();
        wrong["slots"][s]["answers"] = v["slots"][2]["answers"].clone();
        invalid(&wrong);
    }
    let mut wrong = v.clone();
    wrong["slots"][2]["answers"]["Q0"]["ticket"] = ticket(&v, 1, "Q0");
    let stale = review(&wrong);
    assert_eq!(stale["slots"], r["slots"]);
    assert_eq!(stale["questions"]["Q0"]["seen"], "fail");
}

#[test]
fn no_owner_may_borrow_an_ack_from_another_owner_slot_or_plan() {
    let base = batch(pair("common"), 2);
    let mut stale = vec![
        base["slots"][0]["acks"]["A"].clone(),
        base["slots"][1]["acks"]["B"].clone(),
    ];
    for (path, value) in [
        ("/run", json!("next.run")),
        ("/world", json!("physical")),
        ("/clock_epoch", json!(2)),
        ("/batch", json!(2)),
        ("/priority", json!(["Q1", "Q0"])),
        ("/ports/A", digest(&json!("A.2"))),
        ("/questions/Q0/target", json!("same.code.different.tray")),
    ] {
        let mut p = pair("common");
        *p.pointer_mut(path).unwrap() = value;
        stale.push(batch(p, 1)["slots"][0]["acks"]["B"].clone());
    }
    for old in stale {
        let mut v = base.clone();
        v["slots"][0]["acks"]["B"] = old;
        let r = review(&v);
        assert_eq!(r["slots"][0]["votes"], json!({"A":"Q0"}));
        assert_eq!(r["slots"][0]["held"], json!({}));
        assert_eq!(r["slots"][1]["started"], json!({"Q0":ticket(&v,2,"Q0")}));
    }
}

#[test]
fn disjoint_questions_can_launch_while_an_overlapping_vote_expires() {
    let p = plan(
        "common",
        &[
            ("L", "A", &["A", "B"]),
            ("M", "C", &["B", "C"]),
            ("R", "D", &["D"]),
        ],
    );
    let mut v = batch(p, 2);
    answer(&mut v, 1, "L");
    answer(&mut v, 1, "R");
    release(&mut v, 1, "L");
    v["slots"][0]["returns"]
        .as_object_mut()
        .unwrap()
        .remove("A");
    answer(&mut v, 2, "M");
    let r = review(&v);
    assert_eq!(
        r["slots"][0]["started"],
        json!({"L":ticket(&v,1,"L"),"R":ticket(&v,1,"R")})
    );
    assert_eq!(r["slots"][0]["partial"], json!(["C"]));
    assert_eq!(r["slots"][1]["votes"], json!({"B":"M","C":"M"}));
    assert_eq!(r["slots"][1]["held"]["A"]["ticket"], ticket(&v, 1, "L"));
    assert_eq!(r["slots"][1]["held"]["D"]["ticket"], ticket(&v, 1, "R"));
    assert_eq!(r["metrics"]["unique"], 3);
}

#[test]
fn a_large_question_needs_every_owner_even_after_the_first_word_of_bits() {
    let names: Vec<_> = (0..513)
        .map(|i| format!("area.inspection.resource.with.long.name.{i:04}"))
        .collect();
    let all: Vec<_> = names.iter().map(String::as_str).collect();
    let mut v = batch(plan("common", &[("Q", all[0], &all)]), 2);
    v["slots"][0]["acks"]
        .as_object_mut()
        .unwrap()
        .remove(all[512]);
    answer(&mut v, 2, "Q");
    let r = review(&v);
    assert_eq!(r["slots"][0]["partial"], json!(&all[..512]));
    assert_eq!(r["slots"][1]["held"].as_object().unwrap().len(), 513);
    assert_eq!(
        r["questions"]["Q"],
        json!({"seen":"pass","unique":"pass","slot":2})
    );
}

#[test]
fn both_the_old_name_and_the_old_pin_remain_occupied_until_the_original_return() {
    let mut p = plan(
        "common",
        &[
            ("Qnew", "new", &["new"]),
            ("Qold", "old", &["old"]),
            ("Qfree", "B", &["B"]),
        ],
    );
    let previous = digest(&json!("old.ticket"));
    let pin = p["ports"]["new"].clone();
    p["held"]["old"] = json!({"ticket":previous, "pin":pin});
    let mut v = batch(p, 2);
    let exit = json!({"ticket":previous,"pin":pin,"state":"pass","proof":digest(&json!("return"))});
    for name in ["new", "old"] {
        v["slots"][0]["returns"] = json!({(name):exit});
        let r = review(&v);
        assert_eq!(r["slots"][0]["votes"], json!({"B":"Qfree"}));
        let expected = if name == "old" {
            json!({"old":"Qold", "new":"Qnew"})
        } else {
            json!({})
        };
        assert_eq!(r["slots"][1]["votes"], expected);
        assert_eq!(r["slots"][1]["held"]["B"]["ticket"], ticket(&v, 1, "Qfree"));
    }
}
