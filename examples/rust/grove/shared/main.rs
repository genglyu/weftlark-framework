//! One trusted JSON-lines participant for the project's shared strategy suite.
//! No task files, evaluator feedback, hidden state, actuator interface or case IDs.
#![forbid(unsafe_code)]

mod fleet;
mod hand;
mod table;

#[cfg(test)]
mod tests;

use serde::Deserialize;
use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark_wire::parse::parse;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    version: u8,
    domain: String,
    tick_ms: u32,
    tick: u32,
    remaining: u32,
    view: Value,
}

#[derive(Default)]
struct Policy {
    binding: Option<(String, u32, u32)>,
    next: u32,
    table: table::Memory,
    hand: hand::Memory,
}

fn stop() -> Value {
    json!({"op":"stop"})
}

impl Policy {
    fn decide(&mut self, line: &mut [u8]) -> Option<Value> {
        let req: Request = serde_json::from_value(parse(line)?).ok()?;
        let limit = req.tick.checked_add(req.remaining)?;
        if req.version != 1
            || req.tick != self.next
            || !(1..=10000).contains(&req.tick_ms)
            || req.remaining == 0
            || limit > 512
        {
            return None;
        }
        let binding = (req.domain, req.tick_ms, limit);
        if self.binding.get_or_insert_with(|| binding.clone()) != &binding {
            return None;
        }
        let action = match binding.0.as_str() {
            "fleet" => fleet::choose(serde_json::from_value(req.view).ok()?),
            "table" => self.table.choose(serde_json::from_value(req.view).ok()?),
            "hand" => self.hand.choose(
                serde_json::from_value(req.view).ok()?,
                req.tick,
                req.remaining,
            ),
            "custody" => custody(serde_json::from_value(req.view).ok()?),
            _ => return None,
        };
        self.next += 1;
        Some(action)
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Parcel {
    seal: String,
    label: String,
    rack: String,
    checked: bool,
    deposited: bool,
}

// Museum display replicas stay sealed. The station alone handles the container.
fn custody(view: Parcel) -> Value {
    if view.deposited {
        return json!({"op":"clear"});
    }
    if !view.checked {
        return json!({"op":"inspect"});
    }
    if view.seal != "intact"
        || view.label != view.rack
        || !matches!(view.rack.as_str(), "compact" | "long")
    {
        return json!({"op":"defer"});
    }
    json!({"op":"return","rack":view.rack})
}

fn main() -> io::Result<()> {
    let mut policy = Policy::default();
    let mut output = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let mut bytes = line?;
        let action = policy.decide(&mut bytes).ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidData, "invalid experiment request")
        })?;
        writeln!(output, "{action}")?;
        output.flush()?;
    }
    Ok(())
}
