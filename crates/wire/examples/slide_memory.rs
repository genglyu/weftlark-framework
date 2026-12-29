//! Offline replay of trusted slide fixtures. No device or evidence of physical success.
#![forbid(unsafe_code)]
#[path = "../../../examples/codex_lab/replay.rs"]
mod replay;

use serde_json::{Value, json};
use std::io::{self, BufRead};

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

fn main() {
    for line in io::stdin().lock().split(b'\n') {
        let result = line
            .ok()
            .and_then(|mut raw| weftlark_wire::parse::parse(&mut raw))
            .and_then(play);
        println!("{}", result.unwrap_or(Value::Null));
    }
}
