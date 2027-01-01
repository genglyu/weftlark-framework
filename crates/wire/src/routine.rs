//! Routine 1 adapter. Hashing, storage and decoding stay outside the step.
//! Offline records cannot grant authority or prove physical results.
mod table;
pub use table::{Library, Table};

use crate::Names;
use crate::lock::{fields, hex, manifest_id};
use crate::parse::{parse, time};
use crate::usage::hash;
use serde_json::{Value, json};
use weftlark::routine::{Decision, Event, Evidence, Machine, Reading, Run, Step};
use weftlark::{Buffer, Digest, Dynamic, Id, Key, Observe, Shared, Stamp, Write};

fn integer(v: &Value) -> Option<i32> {
    v.as_i64()?.try_into().ok()
}

fn count(v: &Value) -> Option<u32> {
    let n = u32::try_from(v.as_u64()?).ok()?;
    (n > 0).then_some(n)
}

fn name(names: &mut Names, v: &Value, k: &str) -> Option<Id> {
    names.intern(v[k].as_str()?).ok()
}

fn vector(v: &Value, len: usize) -> Option<Shared<i32>> {
    let items = v.as_array()?;
    (items.len() == len).then_some(())?;
    Some(
        items
            .iter()
            .map(integer)
            .collect::<Option<Vec<_>>>()?
            .into(),
    )
}

fn instance(v: &Value, names: &mut Names, axes: usize) -> Option<Run<Dynamic>> {
    fields(
        v,
        &[
            "id",
            "writer",
            "resource",
            "task",
            "generation",
            "starts_ns",
            "deadline_ns",
            "initial",
        ],
    )
    .then_some(())?;
    Some(Run {
        id: name(names, v, "id")?,
        writer: name(names, v, "writer")?,
        key: Key {
            resource: name(names, v, "resource")?,
            task: name(names, v, "task")?,
            generation: count(&v["generation"])?,
        },
        clock: Id::new("local").ok()?,
        context: Id::new("fixture").ok()?,
        starts_ns: time(&v["starts_ns"])?,
        deadline_ns: time(&v["deadline_ns"])?,
        initial: vector(&v["initial"], axes)?,
    })
}

/// One independent lookup in a trusted store. The caller verifies that the
/// acquisition is original, from the bound subject and physical source,
/// against the nominated write and criterion. A missing lookup must fail.
pub struct Acquisition<'a> {
    pub run: &'a Value,
    pub write: Digest,
    pub criterion: &'a str,
    pub proof: Digest,
    pub source: &'a str,
    pub unit: &'a str,
    pub sampled_ns: u64,
    pub value: i32,
}

struct Replay<'a> {
    machine: Machine<'a, Dynamic>,
    stamp: Stamp,
    key: Key,
    run: Id,
    names: Names,
    program: &'a Value,
    ticket: Option<Digest>,
    write: Option<Digest>,
    chain: Digest,
}

impl Replay<'_> {
    fn step(
        &mut self,
        e: &Value,
        run: &Value,
        verify: &impl Fn(&Acquisition<'_>) -> bool,
    ) -> Option<Value> {
        let at = time(&e["at_ns"])?;
        let mut path = Vec::new();
        let stamp = |v: &Value| {
            Some(Stamp {
                sampled_ns: time(&v["sampled_ns"])?,
                ..self.stamp
            })
        };
        let decision = match e["op"].as_str()? {
            "sense"
                if fields(
                    e,
                    &["op", "at_ns", "sampled_ns", "sample", "clear", "values"],
                ) =>
            {
                let frame = Observe {
                    stamp: stamp(e)?,
                    sample: count(&e["sample"])?,
                    clear: e["clear"].as_bool()?,
                    values: vector(&e["values"], self.program["inputs"].as_array()?.len())?,
                };
                self.machine.advance_with(at, Event::Sense(&frame), |i| {
                    path.push(&self.program["nodes"][i]["name"])
                })
            }
            "written" if fields(e, &["op", "at_ns", "ticket", "values"]) => {
                let ticket = hash(&e["ticket"])?;
                let w = Write {
                    key: self.key,
                    seq: self.machine.calls(),
                    starts_ns: at,
                    ends_ns: at + time(&self.program["tick_ns"])?,
                    values: vector(&e["values"], self.program["axes"].as_array()?.len())?,
                };
                let receipt = (Some(ticket) == self.ticket).then_some((self.run, &w));
                self.machine.advance(at, Event::Written(receipt))
            }
            "effect" if fields(e, &["op", "at_ns", "write", "criterion", "readings"]) => {
                let write = hash(&e["write"])?;
                let criterion = name(&mut self.names, e, "criterion")?;
                let mut bound = Some(write) == self.write;
                let mut readings = Vec::new();
                for v in e["readings"].as_array()? {
                    if v.is_null() {
                        readings.push(None);
                        continue;
                    }
                    fields(v, &["source", "unit", "sampled_ns", "value", "proof"]).then_some(())?;
                    let r = Reading {
                        source: name(&mut self.names, v, "source")?,
                        unit: name(&mut self.names, v, "unit")?,
                        stamp: stamp(v)?,
                        proof: hash(&v["proof"])?,
                        value: integer(&v["value"])?,
                    };
                    bound = bound
                        && verify(&Acquisition {
                            run,
                            write,
                            criterion: e["criterion"].as_str()?,
                            proof: r.proof,
                            source: v["source"].as_str()?,
                            unit: v["unit"].as_str()?,
                            sampled_ns: r.stamp.sampled_ns,
                            value: r.value,
                        });
                    readings.push(Some(r));
                }
                let evidence = Evidence {
                    run: self.run,
                    key: self.key,
                    seq: self.machine.calls(),
                    criterion,
                    readings: &readings,
                };
                self.machine
                    .advance(at, Event::Effect(bound.then_some(evidence)))
            }
            "tick" if fields(e, &["op", "at_ns"]) => self.machine.advance(at, Event::Tick),
            "stop" if fields(e, &["op", "at_ns"]) => self.machine.advance(at, Event::Stop),
            _ => return None,
        };
        self.chain = manifest_id(&json!({"prior":hex(&self.chain),"event":e}));
        Some(self.log(decision, path, e))
    }

    fn log(&mut self, step: Step<Dynamic>, path: Vec<&Value>, event: &Value) -> Value {
        use Decision::*;
        let mut result = match step.decision {
            Idle => json!({"op":"idle"}),
            Ignored => json!({"op":"ignored"}),
            Call { action, proposal } => {
                self.ticket = Some(self.chain);
                json!({"op":"call","path":path,"action":self.program["actions"][action]["name"],
                    "seq":proposal.seq,"ticket":hex(&self.chain),"values":proposal.values.as_slice(),
                    "expires_ns":proposal.expires_ns.to_string()})
            }
            Wait => {
                let write = manifest_id(event);
                self.ticket = None;
                self.write = Some(write);
                json!({"op":"wait","write":hex(&write)})
            }
            Next(i) => json!({"op":"next","node":self.program["nodes"][i]["name"]}),
            Ask(reason) => json!({"op":"ask","reason":reason.as_str()}),
            Finish => json!({"op":"finish"}),
        };
        if let Some(f) = step.findings {
            self.write = None;
            result["execution"] = f.execution.as_str().into();
            result["outcome"] = f.outcome.as_str().into();
        }
        result
    }
}

/// Review a synthetic record under the assumption that each supplied reading
/// already identifies a trusted original. For an external evidence archive
/// use [`review_with_originals`]. Neither API touches a device.
pub fn review(data: &Value) -> Option<Value> {
    review_with_originals(data, |_| true)
}

/// Replay with independent verification of each claimed original. The
/// verifier must use a frozen index and be free of side effects. The review
/// checks the whole record for shape, even after the program has stopped.
pub fn review_with_originals(
    data: &Value,
    verify: impl Fn(&Acquisition<'_>) -> bool,
) -> Option<Value> {
    fields(data, &["program", "pin", "run", "events"]).then_some(())?;
    let pin = hash(&data["pin"])?;
    let program = &data["program"];
    let mut names = Names::default();
    let library = Library::decode(program, &mut names)?;
    let table = library.table();
    let run = instance(&data["run"], &mut names, program["axes"].as_array()?.len())?;
    let events = data["events"].as_array()?;
    // Size from the actual transcript, never from an untrusted call budget.
    let slots = events
        .iter()
        .filter_map(|e| e["readings"].as_array())
        .map(Vec::len)
        .sum();
    let mut originals = vec![[0; 32]; slots];
    let mut replay = Replay {
        key: run.key,
        run: run.id,
        stamp: Stamp {
            clock: run.clock,
            context: run.context,
            ..Stamp::default()
        },
        machine: table.open(run, &mut originals).ok()?,
        names,
        program,
        ticket: None,
        write: None,
        chain: manifest_id(&json!({"program":data["pin"],"run":data["run"]})),
    };
    let log = events
        .iter()
        .map(|e| replay.step(e, &data["run"], &verify))
        .collect::<Option<Vec<_>>>()?;
    if manifest_id(program) != pin {
        return Some(json!({"error":"wrong_program"}));
    }
    Some(json!({"state":replay.machine.state().as_str(),"log":log}))
}

/// Strict JSON entry point. One independent offline transcript per line.
pub fn reply(bytes: &mut [u8]) -> Value {
    parse(bytes)
        .and_then(|v| review(&v))
        .unwrap_or_else(|| json!({"error":"invalid_routine"}))
}
