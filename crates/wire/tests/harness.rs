use serde_json::{Value, json};
use weftlark::MAX_TIME;
use weftlark_wire::{
    harness::{Assessment, Job, Next, Task},
    lock::{hash, hex, manifest_id},
};

const ORIGIN: [u8; 32] = [1; 32];

fn snapshot(rule: Value, fact: Value) -> Value {
    let pin = hex(&ORIGIN);
    json!({
        "origin":pin, "parent":pin, "context":pin, "epoch":pin,
        "mapping":pin, "evidence":pin,
        "rules":{"quantity":rule}, "facts":{"quantity":fact},
        "rehearsal":"pass", "trial":"pass"
    })
}

fn check(v: &Value) -> Result<Assessment, &'static str> {
    Assessment::check(v, ORIGIN)
}

fn task() -> Task<'static> {
    Task {
        nonce: "attempt1",
        issued_ns: 10,
        until_ns: 20,
        part: "skill",
        format: "json",
        instructions: "Propose an offline candidate.",
        inputs: [2; 32],
    }
}

fn fit() -> Assessment {
    check(&snapshot(json!(["fit", 10, 20, 0, 30]), json!([21, 25]))).unwrap()
}

fn proposal(job: &Job, bytes: &[u8]) -> Value {
    json!({
        "authoring":"1", "offer":hex(&manifest_id(job.offer())),
        "format":"json", "payload":hex(&hash(bytes)), "tools":{}, "knowledge":{}
    })
}

fn inspect(job: Job, bytes: &[u8]) -> weftlark_wire::harness::Checked {
    let mut p = serde_json::to_vec(&proposal(&job, bytes)).unwrap();
    job.inspect(&mut p, &[bytes]).unwrap()
}

#[test]
fn interval_directions_and_inclusive_boundaries() {
    use Next::*;
    for (rule, fact, expected) in [
        (json!(["capacity", 10, 20]), json!([0, 30]), Compare),
        (json!(["capacity", 10, 20]), json!([10, 20]), Compare),
        (json!(["capacity", 10, 20]), json!([11, 19]), Refuse),
        (json!(["capacity", 10, 20]), json!([20, 30]), Refuse),
        (json!(["domain", 10, 20]), json!([11, 19]), Compare),
        (json!(["domain", 10, 20]), json!([10, 20]), Compare),
        (json!(["domain", 10, 20]), json!([0, 30]), Observe),
        (json!(["domain", 10, 20]), json!([20, 30]), Observe),
        (json!(["domain", 10, 20]), json!([21, 30]), Review),
        (json!(["fit", 10, 20, 0, 30]), json!([10, 20]), Compare),
        (json!(["fit", 10, 20, 0, 30]), json!([0, 30]), Fit),
        (json!(["fit", 10, 20, 0, 30]), json!([0, 31]), Review),
        (json!(["fit", 10, 20, 0, 30]), json!([-1, 1]), Review),
        (
            json!(["domain", i32::MIN, i32::MAX]),
            json!([i32::MIN, i32::MAX]),
            Compare,
        ),
        (json!(["capacity", 10, 20]), Value::Null, Observe),
    ] {
        let v = snapshot(rule, fact);
        let a = check(&v).unwrap();
        assert_eq!(a.next(), expected, "{v}");
        assert_eq!(a.conditions()["quantity"], expected);
    }
}

#[test]
fn malformed_or_missing_records_are_not_assessments() {
    let valid = snapshot(json!(["domain", 10, 20]), json!([12, 15]));
    for key in [
        "origin",
        "parent",
        "context",
        "epoch",
        "mapping",
        "evidence",
        "rules",
        "facts",
        "rehearsal",
        "trial",
    ] {
        let mut v = valid.clone();
        v.as_object_mut().unwrap().remove(key);
        assert_eq!(check(&v).unwrap_err(), "invalid_assessment", "{key}");
    }
    for (key, value) in [
        ("extra", json!(1)),
        ("origin", json!("ABC")),
        ("rules", json!({})),
        ("facts", json!({"other":[12,15]})),
        ("rules", json!({"bad name":["domain",10,20]})),
        ("facts", json!({"quantity":[15,12]})),
        ("facts", json!({"quantity":[0,2147483648_i64]})),
        ("facts", json!({"quantity":[1.5,2]})),
        ("facts", json!({"quantity":[1]})),
        ("facts", json!({"quantity":[1,2,3]})),
        ("rules", json!({"quantity":["fit",10,20,11,30]})),
        ("rules", json!({"quantity":["fit",10,20,0,19]})),
        ("rules", json!({"quantity":["fit",10,20,30,0]})),
        ("rules", json!({"quantity":["domain",20,10]})),
        ("rules", json!({"quantity":["capacity",10,20,30]})),
        ("rules", json!({"quantity":["other",10,20]})),
        ("trial", json!("skipped_unknown")),
        ("rehearsal", Value::Null),
    ] {
        let mut v = valid.clone();
        v[key] = value;
        assert_eq!(check(&v).unwrap_err(), "invalid_assessment", "{v}");
    }
    let mut wrong = valid;
    wrong["origin"] = json!(hex(&[3; 32]));
    assert_eq!(check(&wrong).unwrap_err(), "wrong_origin");
}

#[test]
fn outstanding_reasons_are_retained_and_priority_is_total() {
    let mut v = snapshot(json!(["fit", 10, 20, 0, 30]), json!([21, 25]));
    v["rules"] = json!({
        "fit":["fit",10,20,0,30], "unknown":["domain",10,20],
        "review":["domain",10,20], "hard":["capacity",10,20]
    });
    v["facts"] = json!({"fit":[21,25], "unknown":null, "review":[21,22], "hard":[11,19]});
    v["rehearsal"] = json!("fail");
    v["trial"] = json!("unknown");
    let a = check(&v).unwrap();
    assert_eq!(a.next(), Next::Refuse);
    assert_eq!(a.conditions()["fit"], Next::Fit);
    assert_eq!(a.conditions()["unknown"], Next::Observe);
    assert_eq!(a.conditions()["review"], Next::Review);
    v["facts"]["hard"] = json!([0, 30]);
    assert_eq!(check(&v).unwrap().next(), Next::Review);
    v["facts"]["review"] = json!([10, 20]);
    assert_eq!(check(&v).unwrap().next(), Next::Review);
    v["rehearsal"] = json!("pass");
    assert_eq!(check(&v).unwrap().next(), Next::Observe);
    v["trial"] = json!("fail");
    assert_eq!(check(&v).unwrap().next(), Next::Review);
    v["trial"] = json!("skipped");
    v["facts"]["unknown"] = json!([10, 20]);
    assert_eq!(check(&v).unwrap().next(), Next::Fit);
    v["facts"]["fit"] = json!([10, 20]);
    assert_eq!(check(&v).unwrap().next(), Next::Compare);
}

#[test]
fn only_fit_and_review_open_valid_tasks() {
    for (rule, fact) in [
        (json!(["capacity", 10, 20]), json!([11, 19])),
        (json!(["domain", 10, 20]), Value::Null),
        (json!(["domain", 10, 20]), json!([10, 20])),
    ] {
        assert_eq!(
            check(&snapshot(rule, fact))
                .unwrap()
                .open(task())
                .unwrap_err(),
            "no_authoring_request"
        );
    }
    let mut v = snapshot(json!(["domain", 10, 20]), json!([30, 40]));
    assert!(
        check(&v)
            .unwrap()
            .open(task())
            .unwrap()
            .brief()
            .contains("review")
    );
    v["trial"] = json!("fail");
    assert!(check(&v).unwrap().open(task()).is_ok());
    let a = fit();
    for t in [
        Task {
            nonce: "bad nonce",
            ..task()
        },
        Task {
            format: "",
            ..task()
        },
        Task {
            part: "motor",
            ..task()
        },
        Task {
            instructions: "",
            ..task()
        },
        Task {
            issued_ns: 20,
            ..task()
        },
        Task {
            until_ns: MAX_TIME + 1,
            ..task()
        },
    ] {
        assert_eq!(a.open(t).unwrap_err(), "invalid_task");
    }
    let job = a.open(task()).unwrap();
    assert!(job.brief().contains("fit"));
    assert_eq!(job.offer()["parent"], hex(&ORIGIN));
}

#[test]
fn acceptance_is_once_only_and_bound_to_current_snapshot_and_window() {
    let a = fit();
    let bytes = b"candidate";
    for (now, expected) in [(9, false), (10, true), (19, true), (20, false)] {
        let checked = inspect(a.open(task()).unwrap(), bytes);
        let result = checked.finish(Some(&a), now);
        assert_eq!(result.is_ok(), expected);
        if !expected {
            assert_eq!(result.unwrap_err(), "outside_window");
        }
    }
    assert_eq!(
        inspect(a.open(task()).unwrap(), bytes)
            .finish(None, 12)
            .unwrap_err(),
        "obsolete_assessment"
    );
    for field in ["parent", "context", "epoch", "mapping", "evidence"] {
        let mut v = snapshot(json!(["fit", 10, 20, 0, 30]), json!([21, 25]));
        v[field] = json!(hex(&[8; 32]));
        let changed = check(&v).unwrap();
        assert_eq!(
            inspect(a.open(task()).unwrap(), bytes)
                .finish(Some(&changed), 12)
                .unwrap_err(),
            "obsolete_assessment",
            "{field}"
        );
    }
    let mut v = snapshot(json!(["fit", 10, 20, 0, 30]), json!([21, 25]));
    v["facts"]["quantity"] = json!([22, 25]);
    let changed = check(&v).unwrap();
    assert_eq!(
        inspect(a.open(task()).unwrap(), bytes)
            .finish(Some(&changed), 12)
            .unwrap_err(),
        "obsolete_assessment"
    );
    // Each checked value is consumed by finish. A new job requires a new
    // host-allocated nonce and input binding.
    let old = a.open(task()).unwrap();
    let p = proposal(&old, bytes);
    let new = a
        .open(Task {
            nonce: "attempt2",
            inputs: [4; 32],
            ..task()
        })
        .unwrap();
    let mut raw = serde_json::to_vec(&p).unwrap();
    assert_eq!(new.inspect(&mut raw, &[bytes]).unwrap_err(), "wrong_offer");
}

#[test]
fn malformed_proposals_and_changed_artifacts_are_rejected() {
    let a = fit();
    let bytes = b"candidate";
    let job = a.open(task()).unwrap();
    let p = proposal(&job, bytes);
    let mut raw = b"{".to_vec();
    assert_eq!(
        job.inspect(&mut raw, &[bytes]).unwrap_err(),
        "invalid_authoring"
    );
    for (field, val, reason) in [
        ("offer", json!(hex(&[9; 32])), "wrong_offer"),
        ("format", json!("other"), "wrong_format"),
        (
            "payload",
            json!(hex(&hash(b"changed"))),
            "artifact_mismatch",
        ),
        (
            "tools",
            json!({"bad name":hex(&hash(bytes))}),
            "invalid_authoring",
        ),
        ("knowledge", json!({"x":"bad"}), "invalid_authoring"),
    ] {
        let job = a.open(task()).unwrap();
        let mut q = p.clone();
        q[field] = val;
        let mut raw = serde_json::to_vec(&q).unwrap();
        assert_eq!(
            job.inspect(&mut raw, &[bytes]).unwrap_err(),
            reason,
            "{field}"
        );
    }
    for objects in [
        vec![],
        vec![b"tampered".as_slice()],
        vec![bytes.as_slice(), bytes.as_slice()],
    ] {
        let job = a.open(task()).unwrap();
        let mut raw = serde_json::to_vec(&proposal(&job, bytes)).unwrap();
        assert_eq!(
            job.inspect(&mut raw, &objects).unwrap_err(),
            "artifact_mismatch"
        );
    }
    let job = a.open(task()).unwrap();
    let extra = b"tool";
    let mut p = proposal(&job, bytes);
    p["tools"] = json!({"helper":hex(&hash(extra))});
    let mut raw = serde_json::to_vec(&p).unwrap();
    assert!(
        job.inspect(&mut raw, &[bytes, extra])
            .unwrap()
            .finish(Some(&a), 12)
            .is_ok()
    );
}

#[test]
fn protocol_adaptation_cases_match() {
    let cases: Value = serde_json::from_str(include_str!(
        "../../../protocol/examples/learning/adaptation-cases.json"
    ))
    .unwrap();
    let base = &cases["snapshot"];
    let origin_hex = base["origin"].as_str().unwrap();
    let mut origin = [0u8; 32];
    for (i, byte) in origin.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&origin_hex[i * 2..i * 2 + 2], 16).unwrap();
    }
    let entries = cases["cases"].as_array().unwrap();
    assert_eq!(entries.len(), 18);
    let mut names = std::collections::BTreeSet::new();
    for case in entries {
        let name = case["name"].as_str().unwrap();
        assert!(names.insert(name));
        let mut snapshot = base.clone();
        for (key, value) in case["patch"].as_object().unwrap() {
            if key == "rules" || key == "facts" {
                for (k, v) in value.as_object().unwrap() {
                    snapshot[key][k] = v.clone();
                }
            } else {
                snapshot[key] = value.clone();
            }
        }
        let result = match Assessment::check(&snapshot, origin) {
            Err(error) => error,
            Ok(a) => match a.next() {
                Next::Compare => "compare",
                Next::Fit => "fit",
                Next::Observe => "observe",
                Next::Review => "review",
                Next::Refuse => "refuse",
            },
        };
        assert_eq!(Some(result), case["expected"].as_str(), "{name}");
    }
}
