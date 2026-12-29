//! Offline checker. Accepting a record never changes a running installation.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark_wire::{learning, lock, parse};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let input = parse::parse(&mut line?).ok_or("invalid_learning");
        let reply = match input.and_then(|v| learning::check(&v)) {
            Ok(id) => json!({"error":null, "accepted":lock::hex(&id)}),
            Err(e) => json!({"error":e, "accepted":null}),
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
