//! A downstream Host example. Only synthetic membership and live-dependency
//! checks. No device, grant, write, exit evidence or real-time guarantee.
//! The trusted test adapter sends directory events and interval attestations.
//! It never sends fault times or future notifications to a decision.
#![forbid(unsafe_code)]

use serde_json::{Value, json};
use std::collections::{BTreeMap as Map, BTreeSet as Set};
use std::io::{self, BufRead};
use weftlark::{
    Grade, MAX_TIME,
    usage::{Continuity, Coverage, GuardMode},
};
use weftlark_wire::{
    capability::{Registration, Request},
    lock::manifest_id,
    membership::{Host, Lease, Refusal},
    parse::parse,
};

fn text<'a>(v: &'a Value, key: &str) -> &'a str {
    v[key].as_str().expect("fixture string")
}

fn ns(v: &Value) -> Option<u64> {
    let raw = v.as_str()?;
    let t = raw.parse::<u64>().ok()?;
    (t <= MAX_TIME && t.to_string() == raw).then_some(t)
}

struct Handle {
    member: String,
    instance: u32,
}

fn install(host: &mut Host<Handle>, site: &Value, member: &str, instance: u32) -> &'static str {
    let offers = site["directory"][member].as_object().unwrap();
    let ports = offers
        .iter()
        .map(|(id, offer)| Registration {
            name: id.clone(),
            offer: offer.clone(),
            handle: Handle {
                member: member.to_owned(),
                instance,
            },
        })
        .collect();
    let until = ns(&site["until"]).unwrap();
    let change = host.join(member, instance, until, ports).unwrap();
    assert!(change.retired.is_empty()); // tick always processed first
    change.code
}

// Bind one latch to each selected provider occurrence, including non-leaves.
// Multiple providers can belong to one member. One provider can serve many jobs.
struct Input {
    id: String,
    member: String,
    required: Map<String, String>,
    guard: Continuity,
}

type Route = Vec<Input>;

fn connect(
    id: &str,
    handle: &Handle,
    children: Map<&str, Route>,
    pin: &str,
    channel: &str,
    start: u64,
) -> Option<Route> {
    let required = children
        .iter()
        .map(|(slot, branch)| (slot.to_string(), branch[0].id.clone()))
        .collect();
    // This seal identifies a *health observation* only. The platform would
    // separately authenticate the monitor and check the full grant and C3.
    let seal = manifest_id(&json!({
        "selection":pin,"provider":id,"member":handle.member,"instance":handle.instance,
        "monitor":channel,"epoch":1,"loss_count":0
    }));
    let mut route = vec![Input {
        id: id.to_owned(),
        member: handle.member.clone(),
        required,
        guard: Continuity::new(seal, start)?,
    }];
    route.extend(children.into_values().flatten());
    Some(route)
}

fn bind(host: &mut Host<Handle>, unit: &Value, channel: &str, until: u64) -> (Lease<Route>, Value) {
    let now = host.now();
    let req = &unit["request"];
    let request = || Request {
        scope: req["scope"].clone(),
        goal: req["goal"].clone(),
        at_ns: now,
        busy: Set::new(),
        budget: req["budget"].as_u64().unwrap().try_into().unwrap(),
    };
    let review = |id: &str, _: &Value, _: &Handle| req["checks"].get(id).cloned();
    let (chosen, _) = host
        .preview(text(unit, "job"), until, Set::new(), request(), review)
        .unwrap();
    let expected = chosen.selection();
    let pin = weftlark_wire::lock::hex(&chosen.pin());
    let (mut lease, _) = host
        .bind(&chosen, request(), review, |id, h, branches| {
            connect(id, h, branches, &pin, channel, now)
        })
        .unwrap();
    assert_eq!(expected, lease.candidate().selection());
    let route = host
        .access(&mut lease, now, |inputs, _| {
            inputs
                .iter()
                .map(|p| json!({"provider":p.id,"member":p.member,"requires":p.required}))
                .collect::<Vec<_>>()
        })
        .unwrap();
    let result =
        json!({"selection":expected,"route":route,"pin":pin,"plan":chosen.plan().record()});
    (lease, result)
}

fn coverage(report: &Value) -> Option<Coverage> {
    let intact = match report["intact"].as_str()? {
        "pass" => Grade::Pass,
        "fail" => Grade::Fail,
        "unknown" => Grade::Unknown,
        _ => return None,
    };
    Some(Coverage {
        seal: manifest_id(report.get("identity")?),
        from_ns: ns(&report["from_ns"])?,
        through_ns: ns(&report["through_ns"])?,
        intact,
    })
}

// Assess one candidate location for a final veto. Even a healthy reading
// here cannot attest to a later irreversible write. No write is performed.
// A missing input must never disappear from the test by iterating over reports.
fn check(host: &Host<Handle>, lease: &mut Lease<Route>, event: &Value) -> Value {
    let now = host.now();
    let reports = &event["reports"];
    let mut veto = Map::new();
    let access = host.access(lease, now, |route, _| {
        for input in route {
            let span = reports.get(&input.id).and_then(coverage);
            match input.guard.check(now, span) {
                Grade::Pass => continue,
                Grade::Fail => veto.insert(input.id.clone(), "fail"),
                Grade::Unknown => veto.insert(input.id.clone(), "unknown"),
            };
        }
    });
    let directory = match access {
        Ok(()) => "ok",
        Err(Refusal::Membership(reason)) => reason,
        Err(e) => panic!("unexpected access error: {e:?}"),
    };
    let current = if directory != "ok" || veto.values().any(|v| *v == "fail") {
        "fail"
    } else if veto.is_empty() {
        "pass"
    } else {
        "unknown"
    };
    let health = (directory == "ok").then_some(current);
    let mut result = json!({"last_block_ns":now.to_string(),"job":lease.job(),"access":directory,
           "health":health,"decision":current,"veto":veto,"actual":null});
    // The original inspection-only fixtures ask about now. In the write-gap
    // experiment the proposed time is a hypothesis, never an actual receipt.
    // Coverage ends at now. This adapter has no way to guarantee a future gap.
    if let Some(proposed) = event.get("hypothetical_write_ns") {
        let at = ns(proposed);
        result["hypothetical_write_ns"] = json!(at.map(|t| t.to_string()));
        let protected = at
            .and_then(|t| t.checked_sub(now))
            .is_some_and(|cost| GuardMode::Atomic.covers(now, cost, None));
        if current == "pass" && !protected {
            result["decision"] = json!("unknown");
        }
    }
    result
}

fn run(site: &Value) -> Value {
    assert_eq!(site["scope"]["world"], "simulation");
    let mut host = Host::new(site["scope"].clone()).unwrap();
    let start = ns(&site["start"]).unwrap();
    let until = ns(&site["until"]).unwrap();
    let instance: u32 = site["instance"].as_u64().unwrap().try_into().unwrap();
    let channel = text(site, "monitor");
    assert!(matches!(channel, "interlock" | "interval"));
    assert_eq!(host.tick(start).unwrap().code, "ok");
    for member in site["directory"].as_object().unwrap().keys() {
        assert_eq!(install(&mut host, site, member, instance), "ok");
    }
    let mut selections = Vec::new();
    let mut jobs = Map::new();
    for unit in site["units"].as_array().unwrap() {
        let (lease, record) = bind(&mut host, unit, channel, until);
        selections.push(record);
        assert!(jobs.insert(lease.job().to_owned(), lease).is_none());
    }
    let mut results = Vec::new();
    let mut retired = Set::new();
    for e in site["events"].as_array().unwrap() {
        let at = ns(&e["at_ns"]).unwrap();
        assert!(at < until);
        let tick = host.tick(at).unwrap();
        assert_eq!(tick.code, "ok");
        retired.extend(tick.retired);
        match text(e, "op") {
            "withdraw" => {
                let member = text(e, "member");
                let event = json!({"op":"leave","scope":host.scope_id(),"member":member,
                                   "incarnation":instance,"at_ns":e["at_ns"]});
                let change = host.control(&event).unwrap();
                assert_eq!(change.code, "ok");
                retired.extend(change.retired);
                // Same name and same offers. Only the new instance can join.
                assert_eq!(install(&mut host, site, member, instance), "stale");
                assert_eq!(install(&mut host, site, member, instance + 1), "ok");
            }
            "check" => {
                let lease = jobs.get_mut(text(e, "job")).unwrap();
                let result = check(&host, lease, e);
                if retired.contains(lease.job()) {
                    assert_ne!(result["access"], "ok");
                }
                results.push(result);
            }
            _ => panic!("unexpected fixture event"),
        }
    }
    let timeout = host.tick(until).unwrap();
    assert_eq!(timeout.code, "ok");
    assert!(retired.is_disjoint(&timeout.retired));
    assert_eq!(retired.len() + timeout.retired.len(), jobs.len());
    let mut held = Map::new();
    for lease in jobs.values() {
        for claim in lease.candidate().selection()["claims"].as_array().unwrap() {
            let key = claim.as_str().unwrap();
            assert_eq!(host.owner_of(key), Some(lease.job()));
            assert!(held.insert(key, lease.job()).is_none());
        }
    }
    json!({"bindings":selections,"checks":results,"retired_at_notice":retired,
           "retired_at_timeout":timeout.retired,"held":held})
}

fn main() {
    // Local offline harness only. One complete simulation per JSON line.
    for line in io::stdin().lock().split(b'\n') {
        let site = parse(&mut line.unwrap()).expect("invalid input fixture");
        println!("{}", run(&site));
    }
}
