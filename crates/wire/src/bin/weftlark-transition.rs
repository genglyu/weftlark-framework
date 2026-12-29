//! Evaluate one Transition 1 trace per line.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark::transition::Error;
use weftlark_wire::{parse, transition};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let input = parse::parse(&mut line?);
        let reply = match input
            .as_ref()
            .ok_or(Error::InvalidTransition)
            .and_then(transition::check)
        {
            Ok(decisions) => json!({"error":null,"decisions":decisions}),
            Err(e) => json!({"error":transition::error(e),"decisions":null}),
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
