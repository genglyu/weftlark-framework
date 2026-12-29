//! Offline Authoring 1 proposal checker. No workspace files are opened.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark_wire::{authoring, lock, parse};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let input = parse::parse(&mut line?);
        let reply = match input
            .as_ref()
            .ok_or("invalid_authoring")
            .and_then(authoring::check)
        {
            Ok(id) => json!({"error":null, "proposal_id":lock::hex(&id)}),
            Err(error) => json!({"error":error, "proposal_id":null}),
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
