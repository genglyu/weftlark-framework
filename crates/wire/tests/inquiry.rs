//! Synthetic shared observations. All schedules and proof references are
//! assembled independently of the inquiry reviewer. No actuator or driver.
#[path = "inquiry/evidence.rs"]
mod evidence;
#[path = "inquiry/origins.rs"]
mod origins;
#[path = "inquiry/series.rs"]
mod series;
#[path = "inquiry/station.rs"]
mod station;
#[path = "inquiry/votes.rs"]
mod votes;

use serde_json::{Value, json};
use weftlark_wire::{
    inquiry,
    lock::{hex, manifest_id},
};

fn digest(v: &Value) -> Value {
    json!(hex(&manifest_id(v)))
}

// Each tuple names the question, the requester and the required owners.
// Request order defines initial priority.
fn plan(policy: &str, requests: &[(&str, &str, &[&str])]) -> Value {
    let mut p = json!({
        "world":"simulation", "run":"cell", "clock":"plant", "clock_epoch":1,
        "batch":1, "policy":policy, "priority":[], "ports":{}, "questions":{}, "held":{}
    });
    for &(name, member, owners) in requests {
        let mut needs = json!({});
        for &owner in owners {
            p["ports"][owner] = digest(&json!(["installation", owner, 1]));
            needs[owner] = json!({
                "source":format!("eye.{owner}"), "roles":[format!("role.{owner}")]
            });
        }
        p["priority"].as_array_mut().unwrap().push(json!(name));
        p["questions"][name] = json!({
            "member":member, "order":format!("job.{name}"), "target":format!("tray.{name}"),
            "station":format!("door.{name}"), "occupancy":digest(&json!(["occupied",name])),
            "keeper":"keeper", "verifier":"audit", "accepted_ns":"0", "ready_by_ns":"270000000",
            "until_ns":"273000000", "ttl_ns":"250000000", "needs":needs
        });
    }
    p
}

fn pair(policy: &str) -> Value {
    let both: &[&str] = &["A", "B"];
    plan(policy, &[("Q0", "A", both), ("Q1", "B", both)])
}

fn batch(plan: Value, slots: usize) -> Value {
    let pin = digest(&plan);
    let mut rounds = Vec::new();
    for s in 1..=slots {
        let mut acks = json!({});
        for owner in plan["ports"].as_object().unwrap().keys() {
            acks[owner] = digest(&json!({"plan":pin,"slot":s,"owner":owner}));
        }
        rounds.push(json!({"acks":acks,"answers":{},"returns":{}}));
    }
    json!({"plan":plan,"slots":rounds})
}

fn ticket(v: &Value, s: usize, question: &str) -> Value {
    digest(&json!({"plan":digest(&v["plan"]),"slot":s,"question":question}))
}

fn answer(v: &mut Value, s: usize, name: &str) {
    let ticket = ticket(v, s, name);
    let q = &v["plan"]["questions"][name];
    let mut parts = json!({});
    for (i, (owner, need)) in q["needs"].as_object().unwrap().iter().enumerate() {
        parts[owner] = json!({
            "ticket":ticket, "source":need["source"], "raw":digest(&json!(["raw",ticket,owner])),
            "support":need["roles"], "state":"pass",
            "lower_ns":if i == 0 {"38000000"} else {"58000000"},
            "upper_ns":"184000000", "arrived_ns":"221000000"
        });
    }
    let span = |from: &str, through: &str| {
        json!({
            "ticket":ticket, "occupancy":q["occupancy"], "source":q["keeper"],
            "from_ns":from, "through_ns":through, "state":"pass",
            "proof":digest(&json!(["custody",ticket,from,through]))
        })
    };
    v["slots"][s - 1]["answers"][name] = json!({
        "ticket":ticket, "parts":parts, "ready_ns":"249000000", "check_ns":"270000000",
        "bound_ns":"2000000", "checked_ns":"270500000",
        "custody":[span("38000000","200000000"),span("200000000","270500000")],
        "unique":{"ticket":ticket,"source":q["verifier"],"occupancy":q["occupancy"],
            "at_ns":"270500000","state":"pass","proof":digest(&json!(["unique",ticket]))}
    });
}

fn release(v: &mut Value, s: usize, name: &str) {
    let ticket = ticket(v, s, name);
    let needs = &v["plan"]["questions"][name]["needs"];
    let mut returns = serde_json::Map::new();
    for owner in needs.as_object().unwrap().keys() {
        returns.insert(
            owner.clone(),
            json!({
                "ticket":ticket, "pin":v["plan"]["ports"][owner], "state":"pass",
                "proof":digest(&json!(["exit",ticket,owner]))
            }),
        );
    }
    let existing = &mut v["slots"][s - 1]["returns"];
    existing.as_object_mut().unwrap().extend(returns);
}

fn complete() -> Value {
    let mut v = batch(pair("common"), 1);
    answer(&mut v, 1, "Q0");
    release(&mut v, 1, "Q0");
    v
}

fn review(v: &Value) -> Value {
    let r = inquiry::review(v).expect("well-formed inquiry");
    assert_eq!(r.get("error"), Some(&Value::Null));
    assert_eq!(r["plan"], digest(&v["plan"]));
    r
}

fn invalid(v: &Value) {
    assert_eq!(inquiry::review(v), None);
    assert_eq!(
        inquiry::reply(&mut serde_json::to_vec(v).unwrap()),
        json!({"error":"invalid_inquiry"})
    );
}

#[test]
fn protocol_example_does_not_depend_on_the_order_of_incoming_object_keys() {
    let raw = include_bytes!("../../../protocol/examples/cooperation/inquiry-example.json");
    let example: Value = serde_json::from_slice(raw).unwrap();
    let r = review(&example);
    assert_eq!(r, inquiry::reply(&mut raw.to_vec()));
    assert_eq!(
        r,
        inquiry::reply(&mut serde_json::to_vec(&example).unwrap())
    );
    assert_eq!(
        r["questions"],
        json!({
            "Q0":{"slot":1,"seen":"pass","unique":"unknown"},
            "Q1":{"slot":null,"seen":"unknown","unique":"unknown"},
            "Q2":{"slot":2,"seen":"pass","unique":"pass"}
        })
    );
    assert_eq!(
        r["slots"][1]["held"],
        json!({
            "B":{"ticket":ticket(&example,2,"Q2"),"pin":example["plan"]["ports"]["B"]}
        })
    );
}

#[test]
fn shared_response_and_each_original_return_have_different_meanings() {
    let v = complete();
    let r = review(&v);
    assert_eq!(
        r["slots"],
        json!([{
            "votes":{"A":"Q0","B":"Q0"}, "partial":[], "started":{"Q0":ticket(&v,1,"Q0")},
            "released":["A","B"], "held":{}
        }])
    );
    assert_eq!(
        r["questions"],
        json!({
            "Q0":{"slot":1,"seen":"pass","unique":"pass"},
            "Q1":{"slot":null,"seen":"unknown","unique":"unknown"}
        })
    );
    assert_eq!(
        r["metrics"],
        json!({
            "requests":2,"started":1,"seen":1,"unique":1,"partial":0,
            "max_wait":0,"misses":{"A":0,"B":1}
        })
    );
    assert_eq!(inquiry::reply(&mut serde_json::to_vec(&v).unwrap()), r);
}

#[test]
fn invalid_rosters_and_ambiguous_wire_keys_are_rejected() {
    for (path, value) in [
        ("/priority", json!(["Q0", "Q0"])),
        ("/questions/Q0/needs/A/source", json!("eye.B")),
        ("/questions/Q0/verifier", json!("eye.A")),
    ] {
        let mut p = pair("common");
        *p.pointer_mut(path).unwrap() = value;
        invalid(&batch(p, 1));
    }
    let line = serde_json::to_string(&complete()).unwrap();
    let mut duplicate = line
        .replace(r#""batch":1"#, r#""b\u0061tch":1,"batch":1"#)
        .into_bytes();
    assert_eq!(
        inquiry::reply(&mut duplicate),
        json!({"error":"invalid_inquiry"})
    );
}
