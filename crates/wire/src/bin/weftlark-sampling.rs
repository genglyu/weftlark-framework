//! Check Sampling 1 facts without access to a device or live clock.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark_wire::{parse, sampling};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let input = parse::parse(&mut line?);
        let reply = match input
            .as_ref()
            .ok_or("invalid_sampling")
            .and_then(sampling::check)
        {
            Ok(d) => json!({"error":null,"state":d.state,"reason":d.reason}),
            Err(e) => json!({"error":e,"state":null,"reason":null}),
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
