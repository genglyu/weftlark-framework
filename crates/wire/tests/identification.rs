use serde_json::{Value, json};
use weftlark::Digest;
use weftlark_wire::{
    harness::Assessment,
    identification::{Decision, Study, reply},
    lock::{hex, manifest_id},
};

const ORIGIN: Digest = [1; 32];

fn assessment(fitting: bool) -> Assessment {
    let pin = hex(&ORIGIN);
    let snapshot = json!({
        "origin":pin, "parent":pin, "context":pin, "epoch":pin, "mapping":pin, "evidence":pin,
        "rules":{"mass":["fit",10,20,0,30]},
        "facts":{"mass":if fitting {json!([21,25])} else {json!([10,20])}},
        "rehearsal":"pass", "trial":"pass"
    });
    Assessment::check(&snapshot, ORIGIN).unwrap()
}

fn plan(a: &Assessment, n: usize) -> Value {
    let mut parameters = serde_json::Map::new();
    for i in 0..n {
        parameters.insert(format!("p{i}"), json!(["body", "unit", 0, 10]));
    }
    json!({
        "identification":"1", "attempt":"attempt.1", "assessment":hex(&a.id()),
        "family":hex(&[2;32]), "method":hex(&[3;32]), "criterion":hex(&[4;32]),
        "issued_ns":"10", "until_ns":"20", "probes":2, "witnesses":1,
        "parameters":parameters
    })
}

fn fit(p: &Value, n: usize) -> Value {
    let mut values = serde_json::Map::new();
    for i in 0..n {
        values.insert(format!("p{i}"), json!(5));
    }
    json!({
        "plan":hex(&manifest_id(p)), "samples":[hex(&[5;32]),hex(&[6;32])],
        "values":values, "identifiable":"pass", "envelope":"pass", "evidence":hex(&[7;32])
    })
}

fn checks(f: &Value) -> Vec<Value> {
    vec![json!({"fit":hex(&manifest_id(f)), "sample":hex(&[8;32]), "result":"pass"})]
}

fn reason(d: Decision, next: &str, why: &str) {
    let a = d.answer();
    assert_eq!(a["next"], next, "{a}");
    assert_eq!(a["reason"], why, "{a}");
    assert!(a["candidate"].is_null(), "{a}");
}

#[test]
fn host_freezes_the_whole_group_and_compares_only_after_witness() {
    let a = assessment(true);
    let p = plan(&a, 128);
    let id = manifest_id(&p);
    let f = fit(&p, 128);
    let study = Study::open(p, id, &a, 10).unwrap();
    let frozen = study.freeze(f.clone()).unwrap();
    assert_eq!(frozen.id(), manifest_id(&f));
    assert_eq!(frozen.values(), &f["values"]);
    let result = frozen.finish(Some((&a, id)), 19, checks(&f)).answer();
    assert_eq!(result["next"], "compare");
    assert_eq!(result["reason"], "ready");
    assert!(result["candidate"].as_str().is_some());
    assert_eq!(result.as_object().unwrap().len(), 3);
}

#[test]
fn open_requires_current_fit_approval_and_window() {
    let a = assessment(true);
    let p = plan(&a, 1);
    let id = manifest_id(&p);
    reason(
        Study::open(p.clone(), [0; 32], &a, 12).unwrap_err(),
        "discard",
        "obsolete_plan",
    );
    let other = assessment(false);
    let nonfit_plan = plan(&other, 1);
    let nonfit_id = manifest_id(&nonfit_plan);
    reason(
        Study::open(nonfit_plan, nonfit_id, &other, 12).unwrap_err(),
        "discard",
        "obsolete_plan",
    );
    reason(
        Study::open(p.clone(), id, &other, 12).unwrap_err(),
        "discard",
        "obsolete_plan",
    );
    let mut q = p.clone();
    q["assessment"] = json!(hex(&[9; 32]));
    let qid = manifest_id(&q);
    reason(
        Study::open(q, qid, &a, 12).unwrap_err(),
        "discard",
        "obsolete_plan",
    );
    reason(
        Study::open(p.clone(), id, &a, 9).unwrap_err(),
        "discard",
        "outside_window",
    );
    reason(
        Study::open(p, id, &a, 20).unwrap_err(),
        "discard",
        "outside_window",
    );
}

#[test]
fn finish_rechecks_clock_selection_revocation_and_fit_identity() {
    let a = assessment(true);
    let other = assessment(false);
    let p = plan(&a, 2);
    let id = manifest_id(&p);
    let f = fit(&p, 2);
    let frozen = || {
        Study::open(p.clone(), id, &a, 12)
            .unwrap()
            .freeze(f.clone())
            .unwrap()
    };
    reason(
        frozen().finish(None, 13, checks(&f)),
        "discard",
        "obsolete_plan",
    );
    reason(
        frozen().finish(Some((&other, id)), 13, checks(&f)),
        "discard",
        "obsolete_plan",
    );
    reason(
        frozen().finish(Some((&a, [0; 32])), 13, checks(&f)),
        "discard",
        "obsolete_plan",
    );
    reason(
        frozen().finish(Some((&a, id)), 11, checks(&f)),
        "discard",
        "clock_regressed",
    );
    reason(
        frozen().finish(Some((&a, id)), 20, checks(&f)),
        "discard",
        "outside_window",
    );
    let mut old = checks(&f);
    old[0]["fit"] = json!(hex(&[0; 32]));
    reason(
        frozen().finish(Some((&a, id)), 13, old),
        "discard",
        "wrong_fit",
    );
}

#[test]
fn contradictory_and_reused_evidence_cannot_compare() {
    let a = assessment(true);
    let p = plan(&a, 2);
    let id = manifest_id(&p);
    let f = fit(&p, 2);
    let frozen = || {
        Study::open(p.clone(), id, &a, 12)
            .unwrap()
            .freeze(f.clone())
            .unwrap()
    };
    let mut c = checks(&f);
    c[0]["result"] = json!("fail");
    reason(
        frozen().finish(Some((&a, id)), 13, c),
        "review",
        "contradicted",
    );
    let mut c = checks(&f);
    c[0]["sample"] = f["samples"][0].clone();
    reason(
        frozen().finish(Some((&a, id)), 13, c),
        "discard",
        "reused_sample",
    );
    reason(
        frozen().finish(Some((&a, id)), 13, vec![]),
        "observe",
        "missing_witness",
    );
    let mut changed = f.clone();
    changed["values"]["p1"] = json!(6);
    let frozen = Study::open(p, id, &a, 12).unwrap().freeze(changed).unwrap();
    reason(
        frozen.finish(Some((&a, id)), 13, checks(&f)),
        "discard",
        "wrong_fit",
    );
}

fn patch(packet: &mut Value, changes: &Value) {
    let Some(changes) = changes.as_object() else {
        return;
    };
    for (path, value) in changes {
        let path = format!("/{path}");
        let (parent, key) = path.rsplit_once('/').unwrap();
        let target = packet.pointer_mut(parent).unwrap();
        if let Some(array) = target.as_array_mut() {
            array[key.parse::<usize>().unwrap()] = value.clone();
        } else {
            target
                .as_object_mut()
                .unwrap()
                .insert(key.to_owned(), value.clone());
        }
    }
}

#[test]
fn independent_protocol_cases_match_wire_replies() {
    let table: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/learning/identification-v1-cases.json"
    ))
    .unwrap();
    let cases = table["cases"].as_array().unwrap();
    assert!(cases.len() >= 20);
    for case in cases {
        let mut p = table["base"].clone();
        patch(&mut p, &case["before"]);
        let plan_id = json!(hex(&manifest_id(&p["plan"])));
        p["current"] = plan_id.clone();
        p["fit"]["plan"] = plan_id;
        let fit_id = json!(hex(&manifest_id(&p["fit"])));
        for check in p["checks"].as_array_mut().unwrap() {
            check["fit"] = fit_id.clone();
        }
        patch(&mut p, &case["after"]);
        let raw = case["raw"]
            .as_str()
            .map(str::to_owned)
            .unwrap_or_else(|| p.to_string());
        let expected = &case["expected"];
        let result = reply(&mut raw.into_bytes());
        assert_eq!(
            result,
            json!({"next":expected[0], "reason":expected[1], "candidate":expected[2]}),
            "{}",
            case["name"]
        );
    }
}
