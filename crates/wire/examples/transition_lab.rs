//! Private test harness for examples.transition_lab. One synchronous simulator,
//! one Lock 1 installation, at most one local consultation. No device driver.
//! Input is a trusted fixture. Any discrepancy terminates the experiment.
#![forbid(unsafe_code)]

use serde_json::{Value, json};
use std::{
    cell::Cell,
    io::{self, BufRead, Write as _},
};
use weftlark::{transition::Branch, *};
use weftlark_wire::{
    Names,
    decode::{self, Packet},
    lock, parse, transition as wire,
};

#[derive(Default)]
struct Sim {
    command: Cell<Option<Write<Dynamic>>>,
    barrier: Cell<Option<(u64, Phase)>>,
}
impl Platform<Dynamic> for &Sim {
    fn try_write(&mut self, write: Write<Dynamic>) -> bool {
        assert!(self.command.replace(Some(write)).is_none());
        true
    }
    fn barrier(&mut self, _: Key, now: u64, phase: Phase, _: Cause) {
        assert!(self.barrier.replace(Some((now, phase))).is_none());
    }
}

impl Sim {
    fn report(&self, s: Status, write: Option<Write<Dynamic>>, decision: Value) {
        assert_eq!(self.command.take(), write);
        let action = write.map(|w| {
            json!({
                "seq":w.seq, "values":w.values.as_slice(), "ends_ns":w.ends_ns.to_string(),
            })
        });
        let barrier = self
            .barrier
            .take()
            .map(|(t, p)| json!([t.to_string(), p.as_str()]));
        println!(
            "{}",
            json!({
                "decision":decision, "barrier":barrier,
                "result":{ "ok":true,"code":"ok","phase":s.phase.as_str(),"cause":s.cause.as_str(),
                    "generation":s.generation, "outcome":s.outcome.as_str(), "write":action }
            })
        );
        io::stdout().flush().unwrap();
    }
}

fn main() {
    let mut lines = io::stdin()
        .lock()
        .split(b'\n')
        .map(|line| parse::parse(&mut line.unwrap()).expect("invalid simulator message"));
    let mut names = Names::default();
    let record = lines.next().unwrap();
    let install = lock::preflight(&record, &mut names).unwrap();
    let scope = install.scope;
    assert_eq!(scope.world(), World::Simulation);
    let pin = install.binding_id;
    let device = Sim::default();
    let mut ep = install.open(&device).unwrap();
    device.report(ep.resource().status(), None, Value::Null);
    let clock = Cell::new(0);
    let read = || clock.get();
    let packet = |v: &Value, names: &mut Names| {
        let (inner, origin) = decode::envelope(&v["packet"], scope, names).unwrap();
        let Packet::Timed(i, e) = decode::decode(inner, names).unwrap() else {
            panic!("timed input")
        };
        scope.check(origin, &e).unwrap();
        assert_eq!(i.by, e.role());
        let r = Route {
            binding_id: pin,
            origin,
            by: i.by,
        };
        clock.set(i.at_ns);
        (r, i.key, *e)
    };
    let mut asked = false;
    while let Some(v) = lines.next() {
        if let Some(i) = v.get("intent") {
            assert!(!asked);
            asked = true;
            assert_eq!(i["contract"], record["installed"]["monitor"]);
            assert_eq!(
                (&i["source"], &i["target"]),
                (&json!("steady"), &json!("track"))
            );
            let q = wire::intent(i, &mut names).unwrap();
            let mut g = q.bind(&mut ep, read).unwrap();
            device.report(g.status(), None, Value::Null);
            while g.next_review().is_some() {
                let m = lines.next().expect("truncated consultation");
                let mut decision = Value::Null;
                let mut write = None;
                if let Some(check) = m.get("check") {
                    let c = wire::inspection(check).unwrap();
                    assert_eq!(c.phase, g.status().phase);
                    assert_eq!(c.current, Some(q.id));
                    clock.set(c.now_ns);
                    let (d, w) = g
                        .commit(c.reply, c.frame.map(|f| (f.sample, f.findings)))
                        .unwrap();
                    decision = wire::encode(d);
                    write = w;
                } else {
                    let (route, key, event) = packet(&m, &mut names);
                    if let Event::Propose(p) = event {
                        assert_eq!(key, q.key);
                        let branch = match m["branch"].as_str() {
                            Some("steady") => Branch::Maintain,
                            Some("transfer") => Branch::Transfer,
                            _ => panic!("untagged candidate"),
                        };
                        g.propose(branch, p).unwrap();
                    } else {
                        g.forward(route, key, &event).unwrap();
                    }
                }
                device.report(g.status(), write, decision);
            }
        } else {
            let (route, key, event) = packet(&v, &mut names);
            let write = ep.deliver(route, key, &event, read).unwrap();
            device.report(ep.resource().status(), write, Value::Null);
        }
    }
}
