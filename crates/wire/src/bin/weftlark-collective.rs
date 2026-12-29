//! Offline Collective 1 promotion checks. No installation or dispatch.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark_wire::{collective, lock, parse};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let input = parse::parse(&mut line?).ok_or("invalid_collective");
        let reply = match input.and_then(|v| collective::check(&v)) {
            Ok(id) => json!({"error":null, "accepted":lock::hex(&id)}),
            Err(e) => json!({"error":e, "accepted":null}),
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
