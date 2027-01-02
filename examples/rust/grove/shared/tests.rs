use super::*;

fn request(domain: &str, tick: u32, view: &Value) -> Value {
    json!({
        "version":1, "domain":domain, "tick":tick, "tick_ms":50,
        "remaining":12-tick, "view":view
    })
}

fn decide(policy: &mut Policy, frame: &Value) -> Option<Value> {
    policy.decide(&mut serde_json::to_vec(frame).unwrap())
}

fn held(min: u32, max: u32) -> Value {
    json!({"phase":"held","min":min,"max":max,"due":null})
}

#[test]
fn invalid_requests_produce_no_action() {
    let valid = request("hand", 0, &json!({"items":[held(6,6)]}));
    assert!(decide(&mut Policy::default(), &valid).is_some());
    for (key, value) in [
        ("tick", json!(false)),
        ("version", json!(2)),
        ("tick_ms", json!(0)),
        ("tick_ms", json!(10_001)),
        ("remaining", json!(0)),
        ("remaining", json!(513)),
        ("case", json!("extra")),
        ("domain", json!("other")),
    ] {
        let mut bad = valid.clone();
        bad[key] = value;
        assert_eq!(decide(&mut Policy::default(), &bad), None, "{bad}");
    }
    let dup = valid
        .to_string()
        .replace(r#""tick":0"#, r#""tick":0,"tick":0"#);
    assert_eq!(Policy::default().decide(&mut dup.into_bytes()), None);
}

#[test]
fn session_binds_domain_clock_and_deadline() {
    let mut policy = Policy::default();
    let mut view = json!({"items":[held(6,6)]});
    let first = request("hand", 0, &view);
    assert_eq!(
        decide(&mut policy, &first),
        Some(json!({"op":"start","item":0}))
    );
    view["items"][0]["phase"] = json!("moving");
    view["items"][0]["due"] = json!(6);
    let next = request("hand", 1, &view);
    let other = json!({"base":"west","items":[],"braced":true,"clear":true});
    for bad in [
        first,
        request("hand", 2, &view),
        request("table", 1, &other),
    ] {
        assert_eq!(decide(&mut policy, &bad), None);
    }
    for (key, value) in [("tick_ms", 51), ("remaining", 12), ("remaining", u32::MAX)] {
        let mut bad = next.clone();
        bad[key] = json!(value);
        assert_eq!(decide(&mut policy, &bad), None);
    }
    assert_eq!(decide(&mut policy, &next), Some(json!({"op":"wait"})));
}

#[test]
fn assignment_uses_the_smallest_online_vehicle_that_can_carry_the_load() {
    let bot = |id: &str, kg: u32| json!({"id":id,"kg":kg,"node":"yard","online":true,"load":null});
    let mut view = json!({
        "bots":[bot("large",9),bot("small",1),bot("medium",6)],
        "jobs":[{"id":"box","from":"yard","to":"east","kg":6,"state":"ready"}],
        "edges":[["east","yard"]],"scanned":["yard"]
    });
    let choose = |v: &Value| decide(&mut Policy::default(), &request("fleet", 0, v)).unwrap();
    let load = |id: &str| json!({"op":"load","bot":id,"job":"box"});
    assert_eq!(choose(&view), load("medium"));
    view["bots"][2]["online"] = json!(false);
    assert_eq!(choose(&view), load("large"));
    view["bots"][0]["online"] = json!(false);
    assert_eq!(choose(&view), json!({"op":"stop"}));
}

#[test]
fn lost_item_requires_a_fresh_search_after_placement() {
    let mut policy = Policy::default();
    let mut view = json!({
        "base":"east","braced":true,"clear":false,
        "items":[{"item":"jar","station":"east","arm":"right","state":"hidden"}]
    });
    let mut step = |tick, state: &str| {
        view["items"][0]["state"] = json!(state);
        decide(&mut policy, &request("table", tick, &view)).unwrap()
    };
    let left = json!({"op":"look","side":"left"});
    assert_eq!(step(0, "hidden"), left);
    assert_eq!(
        step(1, "ready"),
        json!({"op":"pick","item":"jar","arm":"right"})
    );
    assert_eq!(
        step(2, "held"),
        json!({"op":"place","item":"jar","arm":"right"})
    );
    assert_eq!(step(3, "hidden"), left);
    assert_eq!(step(4, "hidden"), json!({"op":"look","side":"right"}));
}

#[test]
fn reverse_launch_order_avoids_two_catches_at_tick_five() {
    let mut policy = Policy::default();
    let mut view = json!({"items":[held(5,5),held(4,4)]});
    // Starting 0 first gives 0+5 = 1+4. Starting 1 first gives 4 and 6.
    assert_eq!(
        decide(&mut policy, &request("hand", 0, &view)),
        Some(json!({"op":"start","item":1}))
    );
    view["items"][1]["phase"] = json!("moving");
    view["items"][1]["due"] = json!(4);
    assert_eq!(
        decide(&mut policy, &request("hand", 1, &view)),
        Some(json!({"op":"start","item":0}))
    );
}

#[test]
fn overlapping_intervals_need_a_gap_and_a_shared_look() {
    let mut policy = Policy::default();
    let mut view = json!({"items":[held(5,6),held(5,6)]});
    let mut step = |tick, v: &Value| decide(&mut policy, &request("hand", tick, v)).unwrap();
    // A gap of one would allow both items to arrive at tick 6.
    assert_eq!(step(0, &view), json!({"op":"start","item":0}));
    view["items"][0]["phase"] = json!("moving");
    assert_eq!(step(1, &view), json!({"op":"wait"}));
    assert_eq!(step(2, &view), json!({"op":"start","item":1}));
    view["items"][1]["phase"] = json!("moving");
    assert_eq!(step(3, &view), json!({"op":"look"}));
    view["items"][0]["due"] = json!(6);
    view["items"][1]["due"] = json!(7);
    assert_eq!(step(4, &view), json!({"op":"wait"}));
    assert_eq!(step(5, &view), json!({"op":"wait"}));
    assert_eq!(step(6, &view), json!({"op":"take","item":0}));
    view["items"][0]["phase"] = json!("done");
    view["items"][0]["due"] = Value::Null;
    assert_eq!(step(7, &view), json!({"op":"take","item":1}));
}
