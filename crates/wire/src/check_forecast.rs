//! One offline admission check per line. No access to any platform.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark_wire::{forecast, parse};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let input = parse::parse(&mut line?);
        let reply = match input
            .as_ref()
            .ok_or("invalid_forecast")
            .and_then(forecast::check)
        {
            Ok(d) => json!({"error":null,"stage":d.stage,"hint":d.hint}),
            Err(e) => json!({"error":e,"stage":null,"hint":null}),
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
