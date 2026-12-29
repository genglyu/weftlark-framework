//! Offline replay of trusted slide fixtures. No device or evidence of physical success.
#![forbid(unsafe_code)]
#[path = "../../../examples/codex_lab/replay.rs"]
mod replay;

use serde_json::{Value, json};
use std::io::{self, BufRead, Read, Write};
use weftlark::Buffer;

fn play(mut packet: Value) -> Option<Value> {
    let samples: Vec<Option<[i32; 2]>> = serde_json::from_value(packet["samples"].take()).ok()?;
    let record = replay::play(
        serde_json::from_value(packet["table"].take()).ok()?,
        serde_json::from_value(packet["goal"].take()).ok()?,
        &samples,
    )?;
    let reason = record.request.as_ref().map(weftlark::Id::as_str);
    Some(json!({"writes":record.writes(),"request":reason}))
}

// A private pipe for one synchronous lab episode. The simulator advances only
// when it consumes a committed command. This is not a device transport.
fn read_packet() -> Option<Value> {
    let mut raw = Vec::new();
    io::stdin()
        .lock()
        .take(4096)
        .read_until(b'\n', &mut raw)
        .ok()?;
    if raw.last() != Some(&b'\n') {
        return None;
    }
    weftlark_wire::parse::parse(&mut raw)
}

fn send(message: Value) -> Option<Value> {
    writeln!(io::stdout(), "{message}").ok()?;
    io::stdout().flush().ok()?;
    read_packet()
}

fn simulation() -> Option<Value> {
    let mut setup = read_packet()?;
    if setup.as_object()?.len() != 2 {
        return None;
    }
    let skill = replay::memory::Player::new(
        serde_json::from_value(setup["table"].take()).ok()?,
        serde_json::from_value(setup["goal"].take()).ok()?,
    )?
    .with_watch();
    let out = replay::drive(
        skill,
        |i| {
            let mut row = send(json!({"sense":i}))?;
            if row.as_object()?.len() != 2 || row["tick"].as_u64()? != i as u64 {
                return None;
            }
            serde_json::from_value(row.as_object_mut()?.remove("position")?).ok()
        },
        |w| {
            let commit = json!({"commit":w.seq, "values":w.values.as_slice()});
            send(commit) == Some(json!({"ack":w.seq}))
        },
    )?;
    let reason = out.request.as_ref().map(weftlark::Id::as_str);
    Some(json!({"retired":out.writes().len(), "request":reason}))
}

fn main() {
    let mut args = std::env::args().skip(1);
    if let Some(mode) = args.next() {
        if mode != "--simulation" || args.next().is_some() {
            std::process::exit(2);
        }
        let Some(result) = simulation() else {
            std::process::exit(1);
        };
        println!("{result}");
        return;
    }
    for line in io::stdin().lock().split(b'\n') {
        let result = line
            .ok()
            .and_then(|mut raw| weftlark_wire::parse::parse(&mut raw))
            .and_then(play);
        println!("{}", result.unwrap_or(Value::Null));
    }
}
