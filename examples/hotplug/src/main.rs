//! Downstream simulation app. The trusted harness owns time, installation,
//! independent review and exit observations. Messages here are not a network API.
#![forbid(unsafe_code)]
mod axis;

use axis::Axis;
use serde_json::{Value, json};
use std::{
    collections::BTreeMap as Map,
    io::{self, BufRead, Write},
};
use weftlark_wire::{
    capability::{Registration, Request},
    lock::{hex, manifest_id},
    membership::{Change, Host, Lease, Refusal},
    parse::parse,
};

fn hash(v: &Value) -> String {
    hex(&manifest_id(v))
}
fn text<'a>(v: &'a Value, key: &str) -> &'a str {
    v[key].as_str().unwrap()
}
fn ns(v: &Value, key: &str) -> u64 {
    text(v, key).parse().unwrap()
}

struct Port {
    member: String,
    review: Value,
}

struct Job {
    lease: Lease<Vec<String>>,
    axes: Map<String, Axis>,
    barrier: Option<u64>,
}

struct Cell {
    host: Host<Port>,
    scope: Value,
    jobs: Map<String, Job>,
    generation: u32,
    positions: Map<String, i32>,
}

fn review(_: &str, _: &Value, port: &Port) -> Option<Value> {
    Some(port.review.clone())
}

impl Cell {
    fn new() -> Self {
        let scope = json!({"membership":"1","run":"cell","owner":"lab","world":"simulation",
                         "clock":"sim","clock_epoch":1});
        let host = Host::new(scope).unwrap();
        let scope = json!({"world":"simulation","host":"lab","clock":"sim","epoch":1,
                         "context":hash(&json!("linear.bench.1"))});
        Self {
            host,
            scope,
            jobs: Map::new(),
            generation: 0,
            positions: Map::new(),
        }
    }

    fn dispatch(&mut self, change: Change) -> Value {
        let now = self.host.now();
        for job in &change.retired {
            let old = self.jobs.get_mut(job).unwrap();
            old.barrier = Some(now);
            for axis in old.axes.values_mut() {
                axis.stop(now);
            }
        }
        change.record()
    }

    fn lifecycle(&mut self, mut e: Value) -> Result<Value, Refusal> {
        e["scope"] = json!(self.host.scope_id());
        e["at_ns"] = json!(self.host.now().to_string());
        let change = self.host.control(&e)?;
        Ok(self.dispatch(change))
    }

    fn bind(&mut self, e: &Value) -> Result<Value, Refusal> {
        let job = text(e, "job");
        let now = self.host.now();
        let request = || Request {
            scope: self.scope.clone(),
            goal: e["goal"].clone(),
            at_ns: now,
            busy: Default::default(),
            budget: 4096,
        };
        let (prepared, _) = self.host.preview(
            job,
            ns(e, "until_ns"),
            Default::default(),
            request(),
            review,
        )?;
        let (mut lease, catalog) =
            self.host
                .bind(&prepared, request(), review, |_, port, inputs| {
                    if inputs.is_empty() {
                        Some(vec![port.member.clone()])
                    } else {
                        Some(inputs.into_values().flatten().collect())
                    }
                })?;
        let names = self
            .host
            .access(&mut lease, now, |members, _| members.clone())?;
        self.generation += 1;
        let selection = lease.candidate().selection();
        let axes = names
            .iter()
            .map(|k| {
                let mm = self.positions.get(k).copied().unwrap_or(0);
                (
                    k.clone(),
                    Axis::new(k, job, self.generation, lease.candidate(), now, mm),
                )
            })
            .collect();
        let reply = json!({"code":"ok","selection":selection,"pin":lease.pin(),
                         "catalog":catalog,"plan":lease.candidate().plan().record()});
        self.jobs.insert(
            job.to_owned(),
            Job {
                lease,
                axes,
                barrier: None,
            },
        );
        Ok(reply)
    }

    fn use_axis(&mut self, e: &Value) -> Result<Value, Refusal> {
        let now = self.host.now();
        let id = text(e, "job");
        let job = self
            .jobs
            .get_mut(id)
            .ok_or(Refusal::Membership("unrelated"))?;
        let member = text(e, "member");
        let result = self.host.access(&mut job.lease, now, |_, until| {
            let Some(axis) = job.axes.get_mut(member) else {
                return json!({"code":"not_selected"});
            };
            match text(e, "op") {
                "sample" => json!({"code":"ok","request":axis.sample(now)}),
                "apply" => axis.apply(now, until, &e["reply"]),
                _ => unreachable!(),
            }
        });
        if matches!(result, Err(Refusal::Membership("expired")))
            || result.as_ref().is_ok_and(|r| r["stop"] == true)
        {
            let pin = job.lease.pin().to_owned();
            self.lifecycle(json!({"op":"retire","job":id,"pin":pin}))?;
        }
        result
    }

    fn survey(&mut self, e: &Value) -> Result<Value, Refusal> {
        let now = self.host.now();
        let id = text(e, "job");
        let job = self
            .jobs
            .get_mut(id)
            .ok_or(Refusal::Membership("unrelated"))?;
        if job.lease.pin() != e["pin"] {
            return Err(Refusal::Membership("unrelated"));
        }
        if !job.barrier.is_some_and(|t| t < now) {
            return Err(Refusal::Membership("unproved"));
        }
        // Each motor must exit independently. The domain owner separately
        // accounts for all other dependencies and the shared handoff space.
        for (name, axis) in &mut job.axes {
            if !e["members"][name].is_null() && !axis.exit(now) {
                return Err(Refusal::Membership("unproved"));
            }
        }
        let mut release = e.clone();
        release["op"] = json!("release");
        release["sampled_ns"] = json!(now.to_string());
        release["until_ns"] = json!((now + 1).to_string());
        let reply = self.lifecycle(release)?;
        if reply["code"] == "ok" {
            let cleared = self.jobs.remove(id).unwrap();
            for (name, axis) in cleared.axes {
                self.positions.insert(name, axis.position());
            }
        }
        Ok(reply)
    }

    fn process(&mut self, e: &Value) -> Result<Value, Refusal> {
        match text(e, "op") {
            "hello" => Ok(
                json!({"code":"ok","scope":self.scope,"directory":self.host.scope_id(),
                               "pid":std::process::id()}),
            ),
            "tick" => {
                let change = self.host.tick(ns(e, "at_ns"))?;
                Ok(self.dispatch(change))
            }
            "join" => {
                let member = text(e, "member");
                let port = Port {
                    member: member.to_owned(),
                    review: e["review"].clone(),
                };
                let reg = Registration {
                    name: member.to_owned(),
                    offer: e["offer"].clone(),
                    handle: port,
                };
                let change = self.host.join(
                    member,
                    e["incarnation"].as_u64().unwrap().try_into().unwrap(),
                    ns(e, "until_ns"),
                    vec![reg],
                )?;
                Ok(self.dispatch(change))
            }
            "renew" | "leave" | "drain" | "retire" | "check" => self.lifecycle(e.clone()),
            "survey" => self.survey(e),
            "owner" => Ok(json!({"code":"ok","owner":self.host.owner_of(text(e,"resource"))})),
            "state" => {
                let job = self
                    .jobs
                    .get(text(e, "job"))
                    .ok_or(Refusal::Membership("unrelated"))?;
                Ok(
                    json!({"code":"ok","axes":job.axes.values().map(Axis::state).collect::<Vec<_>>()}),
                )
            }
            "bind" => self.bind(e),
            "sample" | "apply" => self.use_axis(e),
            _ => Err(Refusal::Invalid),
        }
    }
}

fn main() -> io::Result<()> {
    let mut cell = Cell::new();
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let response = parse(&mut line?)
            .ok_or(Refusal::Invalid)
            .and_then(|v| cell.process(&v))
            .unwrap_or_else(|cause| {
                let code = match cause {
                    Refusal::Capability(f) => f.code(),
                    Refusal::Membership(code) => code,
                    _ => "refused",
                };
                json!({"code":code})
            });
        writeln!(out, "{response}")?;
        out.flush()?;
    }
    Ok(())
}
