//! Capture archives can assign different bundle names to the same original.
use super::{answer, batch, complete, hex, inquiry, pair, plan, release, review};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use weftlark::Digest;

const BUNDLE: Digest = [1; 32];
const ORIGINAL: Digest = [2; 32];

fn resolve(key: &Digest) -> Option<BTreeSet<Digest>> {
    let source = if *key == BUNDLE { ORIGINAL } else { *key };
    Some([source].into())
}

fn wrapped() -> Value {
    let mut v = complete();
    v["slots"][0]["answers"]["Q0"]["parts"]["A"]["raw"] = json!(hex(&BUNDLE));
    v
}

#[test]
fn missing_origins_cannot_certify_independence_or_hide_a_known_collision() {
    let v = wrapped();
    let p = plan("common", &[("Q0", "A", &["A", "B", "C"])]);
    let mut triple = batch(p, 1);
    answer(&mut triple, 1, "Q0");
    triple["slots"][0]["answers"]["Q0"]["parts"]["A"]["raw"] = json!(hex(&BUNDLE));
    for empty in [false, true] {
        let inspect = |v: &Value| {
            inquiry::review_with_origins(v, |key| {
                if *key == BUNDLE {
                    empty.then(Default::default)
                } else {
                    Some([*key, ORIGINAL].into())
                }
            })
            .unwrap()
        };
        assert_eq!(inspect(&v)["questions"]["Q0"]["seen"], "unknown");
        // The other two sources already have a known overlap.
        assert_eq!(inspect(&triple)["questions"]["Q0"]["seen"], "fail");
    }
    let r = inquiry::review_with_origins(&v, |key| Some([*key, ORIGINAL].into())).unwrap();
    assert_eq!(r["questions"]["Q0"]["seen"], "fail");
    // A reference submitted as a bundle cannot also be a different source's original.
    let mut alias = v;
    alias["slots"][0]["answers"]["Q0"]["parts"]["B"]["raw"] = json!(hex(&ORIGINAL));
    let r = inquiry::review_with_origins(&alias, |key| {
        let raw = if *key == BUNDLE { ORIGINAL } else { [3; 32] };
        Some([raw].into())
    })
    .unwrap();
    assert_eq!(r["questions"]["Q0"]["seen"], "fail");
}

#[test]
fn a_capture_cannot_prove_custody_uniqueness_or_exit() {
    let inspect = |v: &Value| inquiry::review_with_origins(v, resolve).unwrap();
    let base = wrapped();
    assert_eq!(inspect(&base), review(&base));
    for (path, seen, unique, released) in [
        (
            "/answers/Q0/custody/0",
            "fail",
            "unknown",
            json!(["A", "B"]),
        ),
        ("/answers/Q0/unique", "pass", "fail", json!(["A", "B"])),
        ("/returns/B", "pass", "pass", json!(["A"])),
    ] {
        let mut v = base.clone();
        v["slots"][0].pointer_mut(path).unwrap()["proof"] = json!(hex(&ORIGINAL));
        let r = inspect(&v);
        assert_eq!(
            r["questions"]["Q0"],
            json!({"slot":1,"seen":seen,"unique":unique})
        );
        assert_eq!(r["slots"][0]["released"], released);
    }
}

#[test]
fn simultaneous_aliases_veto_both_but_a_later_alias_cannot_undo_history() {
    for (s, first) in [(1, "fail"), (2, "pass")] {
        let p = plan("common", &[("Q0", "A", &["A"]), ("Q1", "B", &["B"])]);
        let mut v = batch(p, s);
        if s == 2 {
            v["slots"][0]["acks"].as_object_mut().unwrap().remove("B");
        }
        answer(&mut v, 1, "Q0");
        answer(&mut v, s, "Q1");
        let r = inquiry::review_with_origins(&v, |_| Some([ORIGINAL].into())).unwrap();
        assert_eq!(r["questions"]["Q0"]["seen"], first);
        assert_eq!(r["questions"]["Q1"]["seen"], "fail");
    }
}

#[test]
fn a_new_batch_does_not_make_an_archived_original_fresh() {
    let a = wrapped();
    let mut p = pair("common");
    p["batch"] = json!(2);
    let mut b = batch(p, 1);
    answer(&mut b, 1, "Q0");
    release(&mut b, 1, "Q0");
    b["slots"][0]["answers"]["Q0"]["parts"]["B"]["raw"] = json!(hex(&ORIGINAL));
    let series = json!([a, b]);
    let direct = inquiry::review_series(&series).unwrap();
    assert_eq!(direct["members"]["A"]["unique"], 2);
    let r = inquiry::review_series_with_origins(&series, resolve).unwrap();
    assert_eq!(r["members"]["A"]["started"], 2);
    assert_eq!(r["members"]["A"]["seen"], 1);
    assert_eq!(r["members"]["A"]["unique"], 1);
    assert_eq!(r["held"], json!({}));
}
