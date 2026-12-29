//! Offline adapter. Allocation, parsing and I/O stay outside the control library.
#![forbid(unsafe_code)]

use weftlark_wire::{Names, decode, parse};

use decode::Packet;
use serde_json::{Value, json};
use std::{
    cell::Cell,
    io::{self, BufRead, Write as IoWrite},
};
use weftlark::*;

struct Device<'a>(&'a Cell<Option<Write<Dynamic>>>);
impl Platform<Dynamic> for Device<'_> {
    fn try_write(&mut self, w: Write<Dynamic>) -> bool {
        assert_eq!(self.0.replace(Some(w)), None);
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

struct Receiver<'a> {
    scope: Option<Scope>,
    names: Names,
    record: &'a Cell<Option<Write<Dynamic>>>,
    lane: Option<Resource<Device<'a>, (), Dynamic>>,
}

impl Receiver<'_> {
    fn accept(&mut self, input: Packet) -> Check<Option<Write<Dynamic>>> {
        match input {
            Packet::Configure(p) => {
                if self.lane.is_some() {
                    return Err(Error::AlreadyConfigured);
                }
                self.lane = Some(Resource::bind(*p, Device(self.record))?);
                Ok(None)
            }
            Packet::Timed(i, e) => self
                .lane
                .as_mut()
                .ok_or(Error::Unconfigured)?
                .receive(i.at_ns, i.by, i.key, &e),
        }
    }

    fn reply(&mut self, packet: Check<Packet>) -> Value {
        let result = packet.and_then(|v| self.accept(v));
        let recorded = self.record.take();
        assert_eq!(recorded, result.as_ref().ok().cloned().flatten());
        let write = recorded.map(
            |w| json!({"seq":w.seq,"ends_ns":w.ends_ns.to_string(),"values":w.values.as_slice()}),
        );
        let s = self
            .lane
            .as_ref()
            .map_or_else(Status::default, Resource::status);
        json!({
            "ok":result.is_ok(),"code":result.err().map_or("ok",Error::as_str),
            "generation":s.generation, "phase":s.phase.as_str(),
            "cause":s.cause.as_str(),"outcome":s.outcome.as_str(),"write":write,
        })
    }

    fn process(&mut self, line: &mut [u8]) -> Value {
        let packet = parse::parse(line).unwrap_or(Value::Null);
        let Some(scope) = self.scope else {
            let decoded = decode::decode(&packet, &mut self.names);
            return self.reply(decoded);
        };
        let result =
            decode::envelope(&packet, scope, &mut self.names).and_then(|(inner, origin)| {
                let input = decode::decode(inner, &mut self.names);
                match &input {
                    Ok(Packet::Configure(_)) => scope.check_configure(origin)?,
                    Ok(Packet::Timed(_, e)) => scope.check(origin, e)?,
                    Err(_) => {} // Malformed inner records use the base error vocabulary.
                }
                Ok(self.reply(input))
            });
        let (error, reply) = match result {
            Ok(value) => (None, value),
            Err(err) => (Some(err.as_str()), Value::Null),
        };
        json!({"scope":SCOPE_VERSION, "world":"simulation", "run":self.names.resolve(&scope.run()),
               "error": error,"result":reply})
    }
}

fn main() -> io::Result<()> {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let mut names = Names::default();
    let scope = match args.as_slice() {
        [] => None,
        [flag, value] if flag == "--scope" && Id::is_token(value) => {
            Some(Scope::new(World::Simulation, names.intern(value).unwrap()).unwrap())
        }
        _ => {
            eprintln!("usage: weftlark-replay [--scope RUN]");
            std::process::exit(2);
        }
    };
    let record = Cell::new(None);
    let mut peer = Receiver {
        names,
        scope,
        record: &record,
        lane: None,
    };
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", peer.process(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
