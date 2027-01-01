//! Passive in-memory ports. Two visual branches legitimately read one camera.
use super::{bind_facts, decision, observations};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark_wire::{
    capability::{Registration, Request},
    lock::{hex, manifest_id},
    membership::{Candidate, Host, Lease, Refusal},
    peer::{self, PeerReview},
};

type Name = &'static str;
type Graph = BTreeMap<Name, Port>;
type Read = Lease<Vec<String>>;
const ROUTE: [Name; 9] = [
    "desk.review",
    "eye.anchor",
    "frame",
    "ego.local",
    "scan",
    "eye.relative",
    "frame",
    "wire.bay",
    "contact",
];

struct Port {
    member: Name,
    kind: Name,
    contract: Value,
    inputs: BTreeMap<Name, Name>,
    resources: Vec<Name>,
}

fn graph() -> Graph {
    let mut g = Graph::new();
    let mut add = |name, member, kind, contract| {
        g.insert(
            name,
            Port {
                member,
                kind,
                contract,
                inputs: BTreeMap::new(),
                resources: Vec::new(),
            },
        );
    };
    for (id, member, kind, role) in [
        ("desk.review", "desk", "adapter", "review"),
        ("eye.anchor", "car.C", "adapter", "anchor"),
        ("eye.relative", "car.C", "adapter", "relative"),
        ("ego.local", "car.B", "service", "local"),
        ("wire.bay", "bay.circuit", "adapter", "witness"),
    ] {
        add(id, member, kind, peer::port(role).unwrap());
    }
    for (name, member) in [
        ("frame", "camera"),
        ("scan", "lidar"),
        ("contact", "cabinet"),
        ("extra", "spare"),
    ] {
        let mut sensor = json!({
            "interface":name, "revision":"1", "mode":"observe", "frame":"plant",
            "unit":"bit", "result":"presence", "on_loss":"withhold"
        });
        sensor["schema"] = json!(hex(&manifest_id(&sensor)));
        add(name, member, "sensor", sensor);
    }
    g.get_mut("desk.review").unwrap().inputs = [
        ("anchor", "eye.anchor"),
        ("local", "ego.local"),
        ("relative", "eye.relative"),
        ("witness", "wire.bay"),
    ]
    .into();
    for (id, input) in [
        ("eye.anchor", "frame"),
        ("eye.relative", "frame"),
        ("ego.local", "scan"),
        ("wire.bay", "contact"),
    ] {
        g.get_mut(id).unwrap().inputs.insert("source", input);
    }
    g
}

fn scope() -> Value {
    json!({"world":"simulation", "host":"review", "clock":"sim", "epoch":2, "context":hex(&[1;32])})
}

fn need(p: &Port) -> Value {
    json!({"port":p.contract, "kinds":[p.kind], "period_ns":"10", "within_ns":"30", "limits":{}})
}

fn registration(g: &Graph, id: Name) -> Registration<()> {
    let p = &g[id];
    let requires: BTreeMap<_, _> = p
        .inputs
        .iter()
        .map(|(slot, input)| (*slot, need(&g[input])))
        .collect();
    Registration {
        name: id.to_owned(),
        handle: (),
        offer: json!({
            "kind":p.kind, "port":p.contract, "entry":id, "implementation":hex(&[2;32]),
            "calibration":(p.kind == "sensor").then(||hex(&[3;32])), "selection":null,
            "period_ns":"10", "delay_ns":"1", "rated":{}, "resources":p.resources, "requires":requires
        }),
    }
}

fn review(id: &str, offer: &Value, _: &()) -> Option<Value> {
    Some(json!({
        "scope":hex(&manifest_id(&scope())), "offer":hex(&manifest_id(&json!({"id":id,"offer":offer}))),
        "selection":null, "from_ns":"80", "until_ns":"170", "status":"pass",
        "evidence":hex(&manifest_id(&json!({"checked":id}))), "available":{}
    }))
}

fn cell(g: &Graph) -> Host<()> {
    let mut h = Host::new(json!({
        "membership":"1", "world":"simulation", "run":"demo",
        "owner":"lab", "clock":"sim", "clock_epoch":2
    }))
    .unwrap();
    h.tick(100).unwrap();
    for member in g.values().map(|p| p.member).collect::<BTreeSet<_>>() {
        let ports = g
            .iter()
            .filter(|(_, p)| p.member == member)
            .map(|(&id, _)| registration(g, id))
            .collect();
        let until = if member == "camera" { 120 } else { 200 };
        assert_eq!(h.join(member, 1, until, ports).unwrap().code, "ok");
    }
    h
}

fn request(g: &Graph, now: u64) -> Request {
    Request {
        scope: scope(),
        goal: need(&g["desk.review"]),
        at_ns: now,
        busy: Default::default(),
        budget: 32,
    }
}

fn preview(g: &Graph, h: &Host<()>, job: &str) -> Candidate {
    h.preview(job, 160, Default::default(), request(g, h.now()), review)
        .unwrap()
        .0
}

fn bind(g: &Graph, h: &mut Host<()>, candidate: &Candidate) -> Read {
    h.bind(candidate, request(g, h.now()), review, |id, _, inputs| {
        let mut steps = vec![id.to_owned()];
        for branch in inputs.into_values() {
            steps.extend(branch);
        }
        Some(steps)
    })
    .unwrap()
    .0
}

fn ask(lease: &Read) -> (Value, Value) {
    let (mut q, mut d) = observations();
    q["pin"] = json!(lease.pin());
    bind_facts(&q, &mut d);
    (q, d)
}

#[test]
fn shared_observation_has_a_real_route_and_no_exclusive_claims() {
    let g = graph();
    let mut h = cell(&g);
    let a = preview(&g, &h, "locate");
    let s = a.selection();
    assert_eq!(s["claims"], json!([]));
    let owners: Vec<_> = s["members"].as_object().unwrap().keys().collect();
    assert_eq!(
        owners,
        [
            "bay.circuit",
            "cabinet",
            "camera",
            "car.B",
            "car.C",
            "desk",
            "lidar"
        ]
    );
    let mut first = bind(&g, &mut h, &a);
    let b = preview(&g, &h, "other");
    let second = bind(&g, &mut h, &b);
    assert_ne!(first.pin(), second.pin());
    assert_eq!(a.plan().id(), b.plan().id());
    assert_eq!(a.plan().record()["delay_ns"], "9");
    let change = h
        .control(&json!({
            "op":"leave", "at_ns":"100", "scope":h.scope_id(), "member":"spare", "incarnation":1
        }))
        .unwrap();
    assert!(change.retired.is_empty());
    h.access(&mut first, 100, |steps, until| {
        assert_eq!(until, 120);
        assert_eq!(steps.as_slice(), ROUTE);
    })
    .unwrap();

    let (q, d) = ask(&first);
    let result = h.review_peer(&first, 100, &q, &d).unwrap();
    decision(&result, "conditional", &q["before"]);
    assert_eq!(peer::review(100, &q, &d), Some(result));
    assert_eq!(h.review_peer(&second, 100, &q, &d), Err(Refusal::Changed));
    let (q, mut d) = ask(&second);
    d[2]["fact"]["roots"] = json!(["camera.C"]);
    let refused = h.review_peer(&second, 100, &q, &d).unwrap();
    decision(&refused, "unknown", &q["before"]);
}

#[test]
fn public_inspection_reconstructs_each_occurrence_without_calling_a_device() {
    let g = graph();
    let mut h = cell(&g);
    h.control(&json!({
        "op":"leave", "at_ns":"101", "scope":h.scope_id(), "member":"camera", "incarnation":1
    }))
    .unwrap();
    assert_eq!(
        h.join("camera", 2, 120, vec![registration(&g, "frame")])
            .unwrap()
            .code,
        "ok"
    );
    let a = preview(&g, &h, "inspect");
    let lease = bind(&g, &mut h, &a);
    let mut visited = BTreeSet::new();
    let root = h
        .inspect_selection(&lease, 101, |port, offer, children| {
            let i = port.index;
            let provider = ROUTE[i];
            assert_eq!(port.provider, provider);
            assert_eq!(port.member, g[provider].member);
            assert_eq!(port.incarnation, if provider == "frame" { 2 } else { 1 });
            assert_eq!(offer, &registration(&g, provider).offer);
            // Children return their positions, so the two uses of the same
            // frame must stay distinct while sharing an installed identity.
            assert!(children.values().all(|child| visited.contains(child)));
            let expected = match i {
                0 => BTreeMap::from([("anchor", 1), ("local", 3), ("relative", 5), ("witness", 7)]),
                1 | 3 | 5 | 7 => BTreeMap::from([("source", i + 1)]),
                _ => BTreeMap::new(),
            };
            assert_eq!(children, expected);
            assert!(visited.insert(i));
            Ok(i)
        })
        .unwrap();
    assert_eq!(root, 0);
    assert_eq!(visited.len(), ROUTE.len());
    let denied: Result<(), Refusal> = h.inspect_selection(&lease, 101, |port, _, _| {
        assert_ne!(port.index, 0, "a refused branch must not reach the root");
        if port.provider == "frame" {
            Err(Refusal::Changed)
        } else {
            Ok(())
        }
    });
    assert_eq!(denied, Err(Refusal::Changed));
    let stale: Result<(), Refusal> = h.inspect_selection(&lease, 102, |_, _, _| panic!("unpolled"));
    assert_eq!(stale, Err(Refusal::Clock));
    assert!(h.tick(120).unwrap().retired.contains("inspect"));
    let retired: Result<(), Refusal> =
        h.inspect_selection(&lease, 120, |_, _, _| panic!("retired"));
    assert_eq!(retired, Err(Refusal::Membership("retiring")));
}

#[test]
fn a_new_camera_cannot_adopt_the_old_plan_or_its_observations() {
    let g = graph();
    let mut h = cell(&g);
    let a = preview(&g, &h, "locate");
    let old = bind(&g, &mut h, &a);
    let (q, d) = ask(&old);
    let spare = preview(&g, &h, "next");
    let change = h
        .control(&json!({
            "op":"leave", "at_ns":"101", "scope":h.scope_id(), "member":"camera", "incarnation":1
        }))
        .unwrap();
    assert_eq!(change.retired, ["locate".to_owned()].into());
    assert_eq!(
        h.join("camera", 2, 120, vec![registration(&g, "frame")])
            .unwrap()
            .code,
        "ok"
    );
    assert_eq!(
        h.review_peer(&old, 101, &q, &d),
        Err(Refusal::Membership("retiring"))
    );
    let b = preview(&g, &h, "next");
    assert_eq!(spare.plan().id(), b.plan().id());
    assert_ne!(spare.pin(), b.pin());
    assert_eq!(b.selection()["members"]["camera"]["incarnation"], 2);
    assert!(matches!(
        h.bind::<()>(&spare, request(&g, h.now()), review, |_, _, _| panic!(
            "stale preview"
        )),
        Err(Refusal::Changed)
    ));
    let new = bind(&g, &mut h, &b);
    assert_eq!(h.review_peer(&new, 101, &q, &d), Err(Refusal::Changed));
    let (current, _) = ask(&new);
    decision(
        &h.review_peer(&new, 101, &current, &d).unwrap(),
        "unknown",
        &current["before"],
    );

    // A read-only job still owes retirement evidence for every selected member.
    let members: BTreeMap<_, _> = a.selection()["members"]
        .as_object()
        .unwrap()
        .keys()
        .map(|id| {
            (
                id,
                hex(&manifest_id(&json!({"stopped":id,"pin":old.pin()}))),
            )
        })
        .collect();
    let mut release = json!({
        "op":"release","at_ns":"102","scope":h.scope_id(),"job":old.job(),"pin":old.pin(),
        "sampled_ns":"102","until_ns":"130","clear":"pass","members":members,"claims":{}
    });
    let camera = release["members"]
        .as_object_mut()
        .unwrap()
        .remove("camera")
        .unwrap();
    assert_eq!(h.control(&release).unwrap().code, "incomplete");
    release["members"]["camera"] = camera;
    assert_eq!(h.control(&release).unwrap().code, "ok");
    assert_eq!(
        h.review_peer(&old, 102, &q, &d),
        Err(Refusal::Membership("unrelated"))
    );
}

#[test]
fn host_checks_domain_polled_clock_and_whole_path_delay_before_the_question() {
    let g = graph();
    let mut h = cell(&g);
    let a = preview(&g, &h, "locate");
    let lease = bind(&g, &mut h, &a);
    let (q, d) = ask(&lease);
    let mut other = cell(&g);
    let a = preview(&g, &other, "locate");
    let foreign = bind(&g, &mut other, &a);
    assert_eq!(foreign.pin(), lease.pin());
    assert_eq!(
        h.review_peer(&foreign, 100, &q, &d),
        Err(Refusal::Membership("unrelated"))
    );
    assert_eq!(
        h.review_peer(&lease, 101, &Value::Null, &d),
        Err(Refusal::Clock)
    );
    assert_eq!(
        h.review_peer(&lease, 100, &q, &Value::Null),
        Err(Refusal::Invalid)
    );
    h.tick(110).unwrap();
    decision(
        &h.review_peer(&lease, 110, &q, &d).unwrap(),
        "conditional",
        &q["before"],
    );
    h.tick(111).unwrap();
    assert_eq!(
        h.review_peer(&lease, 111, &q, &d),
        Err(Refusal::Membership("expired"))
    );
}

fn reject(g: Graph) {
    // Capability and Membership permit this graph. Peer review is stricter.
    let mut h = cell(&g);
    let a = preview(&g, &h, "locate");
    let mut lease = bind(&g, &mut h, &a);
    let (q, d) = ask(&lease);
    assert!(h.access(&mut lease, 100, |_, _| ()).is_ok());
    assert_eq!(h.review_peer(&lease, 100, &q, &d), Err(Refusal::Changed));
}

#[test]
fn common_causes_in_the_selected_graph_override_independent_looking_reports() {
    for source in ["frame", "scan"] {
        let mut g = graph();
        g.get_mut("wire.bay")
            .unwrap()
            .inputs
            .insert("source", source);
        reject(g);
    }
    // Different IDs and different contracts can hide the same member.
    for member in ["car.B", "car.C", "lidar", "camera"] {
        let mut g = graph();
        g.get_mut("contact").unwrap().member = member;
        reject(g);
    }
}

#[test]
fn all_roles_match_the_pinned_provider_and_observation_contract() {
    for id in [
        "desk.review",
        "eye.anchor",
        "eye.relative",
        "ego.local",
        "wire.bay",
    ] {
        let mut g = graph();
        g.get_mut(id).unwrap().contract["schema"] = json!(hex(&[9; 32]));
        reject(g);
    }
    for id in ["desk.review", "wire.bay", "frame"] {
        let mut g = graph();
        g.get_mut(id).unwrap().kind = "behavior";
        reject(g);
    }
    let mut g = graph();
    g.get_mut("desk.review").unwrap().kind = "service";
    reject(g);
    let mut g = graph();
    g.get_mut("contact").unwrap().resources.push("fixture");
    reject(g);
    let mut g = graph();
    g.get_mut("frame").unwrap().contract["mode"] = json!("command");
    reject(g);
    let mut g = graph();
    g.get_mut("desk.review").unwrap().inputs.remove("local");
    reject(g);
    let mut g = graph();
    g.get_mut("desk.review")
        .unwrap()
        .inputs
        .insert("fifth", "extra");
    reject(g);
    let mut g = graph();
    let slots = &mut g.get_mut("desk.review").unwrap().inputs;
    slots.insert("anchor", "eye.relative");
    slots.insert("relative", "eye.anchor");
    reject(g);
    let g = graph();
    let mut h = cell(&g);
    let a = preview(&g, &h, "locate");
    let lease = bind(&g, &mut h, &a);
    let (mut q, mut d) = ask(&lease);
    // A well-formed query need not describe the route actually selected.
    q["providers"]["anchor"] = json!("other.eye");
    d[0]["fact"]["provider"] = json!("other.eye");
    bind_facts(&q, &mut d);
    decision(
        &peer::review(100, &q, &d).unwrap(),
        "conditional",
        &q["before"],
    );
    assert_eq!(h.review_peer(&lease, 100, &q, &d), Err(Refusal::Changed));
    let (a, _) = h
        .preview(
            "claimed",
            160,
            ["arm".to_owned()].into(),
            request(&g, 100),
            review,
        )
        .unwrap();
    let claimed = bind(&g, &mut h, &a);
    let (q, d) = ask(&claimed);
    assert_eq!(h.review_peer(&claimed, 100, &q, &d), Err(Refusal::Changed));
}

mod receiver {
    use super::*;
    use weftlark_wire::peer::ObservationSet;

    fn manifest() -> Value {
        serde_json::from_str(include_str!(
            "../../../../protocol/examples/cooperation/peer-dependencies.json"
        ))
        .unwrap()
    }

    fn scene(m: &Value) -> (Host<()>, Read, Value, Value) {
        let g = graph();
        let mut h = cell(&g);
        let a = preview(&g, &h, "locate");
        let lease = bind(&g, &mut h, &a);
        let (mut q, mut d) = ask(&lease);
        q["independence"] = json!(hex(&manifest_id(m)));
        bind_facts(&q, &mut d);
        (h, lease, q, d)
    }

    fn receive(q: &Value, m: &Value, d: &Value) -> ObservationSet {
        let mut set = ObservationSet::new(q.clone(), m).unwrap();
        for delivery in d.as_array().unwrap() {
            set.record(delivery.clone()).unwrap();
        }
        assert_eq!(set.question(), q);
        assert_eq!(set.deliveries(), d);
        set
    }

    #[test]
    fn receiver_binds_the_assessed_manifest_and_the_local_prior() {
        let m = manifest();
        let (h, lease, mut q, d) = scene(&m);
        assert_eq!(
            crate::example()["question"]["independence"],
            q["independence"]
        );
        let mut set = receive(&q, &m, &d);
        let mut invalid = d[0].clone();
        invalid["authority"] = json!("pass");
        assert_eq!(set.record(invalid.clone()), Err(Refusal::Invalid));
        assert_eq!(set.deliveries()[3], invalid);
        assert_eq!(set.review(&h, &lease, 100), Err(Refusal::Invalid));
        let mut other = m.clone();
        other["assessment"] = json!(hex(&[9; 32]));
        assert_eq!(
            ObservationSet::new(q.clone(), &other).err(),
            Some(Refusal::Changed)
        );
        q["roots"] = json!(["local.lidar"]);
        assert_eq!(ObservationSet::new(q, &m).err(), Some(Refusal::Changed));
    }

    #[test]
    fn two_names_for_one_survey_do_not_make_an_independent_witness() {
        let mut m = manifest();
        // tag.table and wire.survey reach the same root via different branches.
        let p = &mut m["parents"];
        p["wire.survey"] = json!(["cabinet", "station.map", "wire.install"]);
        p["station.map"] = json!(["survey.alias"]);
        p["survey.alias"] = json!(["layout"]);
        let (h, lease, q, mut d) = scene(&m);
        // Without the receiver-owned graph these three declarations look sufficient.
        decision(
            &peer::review(100, &q, &d).unwrap(),
            "conditional",
            &q["before"],
        );
        let mut set = ObservationSet::new(q.clone(), &m).unwrap();
        set.record(d[0].clone()).unwrap();
        set.record(d[1].clone()).unwrap();
        assert_eq!(set.record(d[2].clone()), Err(Refusal::Changed));
        assert_eq!(set.deliveries(), &d);
        assert_eq!(set.review(&h, &lease, 100), Err(Refusal::Changed));
        d[2]["fact"]["roots"] = json!(["cabinet", "layout", "observer.identity", "wire.install"]);
        // A well-formed correction cannot erase the earlier omission.
        set.record(d[2].clone()).unwrap();
        assert_eq!(set.deliveries().as_array().unwrap().len(), 4);
        assert_eq!(set.deliveries()[3], d[2]);
        assert_eq!(set.review(&h, &lease, 100), Err(Refusal::Changed));
        // Compare a separate history that had all the roots from the start.
        let complete = receive(&q, &m, &d);
        let result = complete.review(&h, &lease, 100).unwrap();
        decision(&result, "unknown", &q["before"]);
        assert_eq!(result["shared_roots"], json!(["layout"]));
    }

    #[test]
    fn a_conflicting_report_cannot_be_erased_by_retransmission_or_reconnection() {
        let m = manifest();
        let (mut h, lease, q, d) = scene(&m);
        let mut set = receive(&q, &m, &d);
        decision(
            &set.review(&h, &lease, 100).unwrap(),
            "conditional",
            &q["before"],
        );
        let mut changed = d[2].clone();
        changed["fact"]["support"] = json!(["bay.right"]);
        set.record(changed.clone()).unwrap();
        set.record(d[2].clone()).unwrap();
        let result = set.review(&h, &lease, 100).unwrap();
        decision(&result, "conflict", &q["before"]);
        assert_eq!(set.deliveries()[3], changed);
        assert_eq!(set.deliveries()[4], d[2]);
        h.control(&json!({
            "op":"leave","at_ns":"101","scope":h.scope_id(),"member":"camera","incarnation":1
        }))
        .unwrap();
        let g = graph();
        assert_eq!(
            h.join("camera", 2, 120, vec![registration(&g, "frame")])
                .unwrap()
                .code,
            "ok"
        );
        let a = preview(&g, &h, "next");
        let replacement = bind(&g, &mut h, &a);
        assert_eq!(
            set.review(&h, &lease, 101),
            Err(Refusal::Membership("retiring"))
        );
        assert_eq!(set.review(&h, &replacement, 101), Err(Refusal::Changed));
        assert_eq!(set.deliveries().as_array().unwrap().len(), 5);
    }

    #[test]
    fn every_selected_role_requires_a_closed_acyclic_dependency_graph() {
        let (mut q, _) = observations();
        for malformed in [
            json!(["layout", "layout"]),
            json!(["tag.install", "layout"]),
            json!([null]),
        ] {
            let mut m = manifest();
            m["parents"]["tag.table"] = malformed;
            q["independence"] = json!(hex(&manifest_id(&m)));
            assert_eq!(
                ObservationSet::new(q.clone(), &m).err(),
                Some(Refusal::Invalid)
            );
        }
        for role in ["eye.anchor", "ego.local", "eye.relative", "wire.bay"] {
            for cycle in [false, true] {
                let mut m = manifest();
                let p = &mut m["parents"];
                p[role] = json!(["branch"]);
                p["branch"] = json!(["leaf"]);
                if cycle {
                    p["leaf"] = json!(["branch"]);
                }
                q["independence"] = json!(hex(&manifest_id(&m)));
                assert_eq!(
                    ObservationSet::new(q.clone(), &m).err(),
                    Some(Refusal::Changed)
                );
            }
        }
    }

    #[test]
    fn a_deep_shared_camera_graph_keeps_the_original_root_set() {
        let mut m = manifest();
        let p = &mut m["parents"];
        let mut tail = "camera.C".to_owned();
        for i in 0..2048 {
            let name = format!("layer.{i}");
            p[&name] = json!([tail]);
            tail = name;
        }
        p["image.left"] = json!([tail]);
        p["image.right"] = json!([tail]);
        p["eye.frame"] = json!(["image.left", "image.right"]);
        let (h, lease, q, d) = scene(&m);
        let result = receive(&q, &m, &d).review(&h, &lease, 100).unwrap();
        decision(&result, "conditional", &q["before"]);
    }
}
