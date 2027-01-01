//! The receiver resolves aliases in its archive, independently of the sender.
use super::{active::link, digest, hex, manifest_id};
use serde_json::{Value, json};
use weftlark::Digest;
use weftlark_wire::visibility::{Origin, reply_origins, review, review_view, review_with_origins};

const E_FACT: &str = "/attempts/1/fact/proof";

fn samples() -> (Value, Value) {
    (
        serde_json::from_str(include_str!(
            "../../../../protocol/examples/cooperation/visibility-example.json"
        ))
        .unwrap(),
        serde_json::from_str(include_str!(
            "../../../../protocol/examples/cooperation/visibility-view.json"
        ))
        .unwrap(),
    )
}

fn tip(branch: &Value) -> Digest {
    let steps = branch["steps"].as_array().unwrap();
    manifest_id(steps.last().unwrap_or(&branch["source"]))
}

fn inspect(v: &Value, views: &[Value], path: &str, origin: Origin) -> Option<Value> {
    let key = v.pointer(path).unwrap();
    review_with_origins(v, views, |id| {
        if key == &hex(id) {
            origin.clone()
        } else {
            Origin::Independent
        }
    })
}

#[test]
fn all_fact_origins_must_be_known_and_each_branch_must_match() {
    let (v, full) = samples();
    let mut prefix = full.clone();
    prefix["steps"].as_array_mut().unwrap().pop();
    let tips = [tip(&full), tip(&prefix)];
    let views = [prefix, full];
    for origin in [
        Origin::Matches([tips[0]].into()),
        Origin::Matches(tips.into()),
    ] {
        assert_eq!(inspect(&v, &views, E_FACT, origin), review(&v));
    }
    for origin in [
        Origin::Unknown,
        Origin::Matches(Default::default()),
        Origin::Matches([tips[0], [0; 32]].into()),
    ] {
        let r = inspect(&v, &views, E_FACT, origin).unwrap();
        assert_eq!(r["attempts"][1]["fact"], "unknown");
        assert_eq!(r["attempts"][1]["order"], "unknown");
        assert_eq!(r["held"], true);
    }
    let mut changed = views;
    changed[0]["now_ns"] = json!("46");
    let r = inspect(
        &v,
        &changed,
        E_FACT,
        Origin::Matches([tips[0], tips[1], [0; 32]].into()),
    )
    .unwrap();
    assert_eq!(r["attempts"][1]["fact"], "fail");
    assert_eq!(r["held"], true);
}

#[test]
fn matching_a_fact_requires_the_correct_scope_pair_pin_and_deadline() {
    let (v, base) = samples();
    for (path, replacement, grade) in [
        ("/source/world", json!("physical"), "fail"),
        ("/source/run", json!("other"), "fail"),
        ("/source/clock", json!("cell"), "fail"),
        ("/source/clock_epoch", json!(4), "fail"),
        ("/source/observer", json!("D"), "fail"),
        ("/source/subject", json!("B"), "fail"),
        ("/source/pin", digest(&json!("previous")), "fail"),
        ("/now_ns", json!("44"), "fail"),
        ("/steps/1/until_ns", json!("79"), "fail"),
        ("/steps/1/until_ns", json!("80"), "pass"),
        ("/steps/1/until_ns", json!("81"), "pass"),
        ("/steps/1/relative/state", json!("unknown"), "unknown"),
        ("/steps/1/relative/state", json!("fail"), "fail"),
    ] {
        let mut branch = base.clone();
        *branch.pointer_mut(path).unwrap() = replacement;
        let root = digest(&branch["source"]);
        let mut parent = root.clone();
        for step in branch["steps"].as_array_mut().unwrap() {
            step["parent"] = parent;
            step["relative"]["on"] = root.clone();
            parent = digest(step);
        }
        let origin = Origin::Matches([tip(&branch)].into());
        let r = inspect(&v, &[branch], E_FACT, origin).unwrap();
        assert_eq!(r["attempts"][1]["fact"], grade, "{path}");
        assert_eq!(r["held"], grade != "pass");
    }
}

#[test]
fn renamed_matching_material_cannot_support_any_other_stage() {
    let (v, view) = samples();
    let origin = Origin::Matches([tip(&view)].into());
    for (path, field, held) in [
        (
            "/attempts/1/suggestion/proof",
            "/attempts/1/suggestion",
            true,
        ),
        ("/attempts/1/order/proof", "/attempts/1/order", true),
        ("/stop/proof", "/stopped", true),
        ("/exit/proof", "/exit", true),
        ("/recheck/observations/qr/raw", "/own", false),
        ("/recheck/proof", "/recovered", false),
    ] {
        for outcome in [origin.clone(), Origin::Unknown] {
            let expected = if outcome == Origin::Unknown || field.ends_with("/order") {
                "unknown"
            } else {
                "fail"
            };
            let r = inspect(&v, std::slice::from_ref(&view), path, outcome).unwrap();
            assert_eq!(r["attempts"][1]["fact"], "pass");
            assert_eq!(r.pointer(field).unwrap(), expected, "{path}");
            assert_eq!(r["held"], held);
            assert_ne!(r["recovered"], "pass");
        }
    }
}

#[test]
fn a_claim_of_independence_cannot_override_an_identifiable_copy() {
    let (base, branch) = samples();
    let report = review_view(&branch).unwrap();
    let stale = digest(&json!("rejected.binding"));
    let mut other = branch.clone();
    other["steps"][1]["relative"]["on"] = stale.clone();
    other["steps"][1]["output"] = digest(&json!("rejected.file"));
    assert_eq!(review_view(&other).unwrap()["match"], "fail");
    let source = &branch["source"];
    let step = &branch["steps"][0];
    let views = [branch.clone(), other];
    assert_eq!(
        review_with_origins(&base, &views, |_| Origin::Independent),
        review(&base)
    );
    for material in [
        stale,
        digest(&branch),
        digest(&report),
        digest(source),
        source["raw"].clone(),
        source["calibration"].clone(),
        digest(&source["streams"]["rear"]),
        source["streams"]["rear"]["capture"].clone(),
        digest(step),
        digest(&step["relative"]),
        digest(&step["removed"]),
        step["method"].clone(),
        step["relative"]["proof"].clone(),
        step["output"].clone(),
        digest(&branch["steps"][1]),
    ] {
        for (path, field) in [
            (E_FACT, "/attempts/1/fact"),
            ("/exit/proof", "/exit"),
            ("/recheck/observations/front/raw", "/own"),
        ] {
            let mut v = base.clone();
            *v.pointer_mut(path).unwrap() = material.clone();
            link(&mut v);
            assert_eq!(review(&v).unwrap()["recovered"], "pass");
            let r = review_with_origins(&v, &views, |_| Origin::Independent).unwrap();
            assert_eq!(
                r.pointer(field).unwrap(),
                "fail",
                "{path} supplied {material}"
            );
        }
    }
}

#[test]
fn the_archive_allows_shared_prefixes_but_no_ambiguous_tip_or_output() {
    let (v, full) = samples();
    let inspect =
        |other: Value| review_with_origins(&v, &[full.clone(), other], |_| Origin::Independent);
    assert!(inspect(full.clone()).is_none());
    let mut other = full.clone();
    other["now_ns"] = json!("44");
    assert!(inspect(other).is_none());
    let mut other = full.clone();
    other["steps"][1]["removed"]["rear"] = json!([1]);
    assert!(review_view(&other).is_some());
    assert_ne!(tip(&other), tip(&full));
    assert!(inspect(other.clone()).is_none());
    other["steps"][1]["output"] = digest(&json!("different.file"));
    assert_eq!(inspect(other.clone()), review(&v));
    other["steps"][1]["parent"] = digest(&other["source"]);
    assert!(inspect(other).is_none());
}

#[test]
fn neither_archive_order_can_make_a_derived_step_a_fresh_capture() {
    let (v, branch) = samples();
    let mut raw = branch.clone();
    raw["steps"] = json!([]);
    let inspect = |a: &Value, b: &Value| {
        review_with_origins(&v, &[a.clone(), b.clone()], |_| Origin::Independent)
    };
    assert_eq!(inspect(&raw, &branch), review(&v));
    for step in branch["steps"].as_array().unwrap() {
        for derived in [step["output"].clone(), digest(step)] {
            for path in ["/source/raw", "/source/streams/front/capture"] {
                let mut other = raw.clone();
                *other.pointer_mut(path).unwrap() = derived.clone();
                assert_eq!(review_view(&other).unwrap()["match"], "pass");
                assert!(inspect(&branch, &other).is_none(), "{path}");
                assert!(inspect(&other, &branch).is_none(), "{path}");
            }
        }
    }
}

fn line() -> Value {
    let (v, branch) = samples();
    let mut origins = json!({});
    for attempt in v["attempts"].as_array().unwrap() {
        for stage in ["fact", "suggestion", "order"] {
            origins[attempt[stage]["proof"].as_str().unwrap()] = json!("independent");
        }
    }
    for stage in ["stop", "exit", "recheck"] {
        origins[v[stage]["proof"].as_str().unwrap()] = json!("independent");
    }
    for item in v["recheck"]["observations"].as_object().unwrap().values() {
        origins[item["raw"].as_str().unwrap()] = json!("independent");
    }
    origins[v.pointer(E_FACT).unwrap().as_str().unwrap()] = json!([hex(&tip(&branch))]);
    json!({"history":v,"views":[branch],"origins":origins})
}

fn decode(v: &Value) -> Value {
    reply_origins(&mut serde_json::to_vec(v).unwrap())
}

#[test]
fn the_local_archive_reader_requires_explicit_evidence_for_each_proof() {
    let mut v = line();
    v["origins"][hex(&[9; 32])] = json!("independent");
    assert_eq!(decode(&v), review(&v["history"]).unwrap());
    let key = v["history"]["exit"]["proof"].as_str().unwrap().to_owned();
    v["origins"].as_object_mut().unwrap().remove(&key);
    let missing = decode(&v);
    assert_eq!(missing["exit"], "unknown");
    assert_eq!(missing["held"], true);
    for unknown in [Value::Null, json!([])] {
        v["origins"][&key] = unknown;
        assert_eq!(decode(&v), missing);
    }
    v["origins"][key] = json!([hex(&tip(&v["views"][0]))]);
    assert_eq!(decode(&v)["exit"], "fail");
}

#[test]
fn a_missing_local_capture_does_not_restore_an_exited_obligation() {
    let mut v = line();
    let key = v["history"]["recheck"]["observations"]["rear"]["raw"]
        .as_str()
        .unwrap()
        .to_owned();
    for (entry, grade) in [
        (Value::Null, "unknown"),
        (json!([hex(&tip(&v["views"][0]))]), "fail"),
    ] {
        v["origins"][&key] = entry;
        let result = decode(&v);
        assert_eq!(result["held"], false);
        assert_eq!(result["own"], grade);
        assert_eq!(result["recovered"], grade);
    }
}

#[test]
fn malformed_archive_lines_have_one_unambiguous_error() {
    let invalid = json!({"error":"invalid_origins"});
    let base = line();
    let id = hex(&tip(&base["views"][0]));
    for value in [
        json!([id, id]),
        json!([null]),
        json!(true),
        json!("unknown"),
    ] {
        let mut v = base.clone();
        v["origins"][&id] = value;
        assert_eq!(decode(&v), invalid);
    }
    for (path, wrong) in [
        ("/views", json!({})),
        ("/origins", json!({"bad":null})),
        ("/history", Value::Null),
    ] {
        let mut v = base.clone();
        *v.pointer_mut(path).unwrap() = wrong;
        assert_eq!(decode(&v), invalid);
    }
    let mut extra = base.clone();
    extra["kind"] = json!("visibility");
    assert_eq!(decode(&extra), invalid);
    let mut duplicate = serde_json::to_string(&base)
        .unwrap()
        .replacen(r#""origins":{"#, r#""origins":{},"origins":{"#, 1)
        .into_bytes();
    assert_eq!(reply_origins(&mut duplicate), invalid);
}
