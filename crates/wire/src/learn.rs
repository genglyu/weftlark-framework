//! Offline checker. Accepting a record never changes a running installation.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark_wire::{comparison, learning, lock, parse};

fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let plan = match args.as_slice() {
        [] => None,
        [mode, pin] if mode == "--comparison" => Some(pin),
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "usage: weftlark-learn [--comparison PLAN_ID]",
            ));
        }
    };
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let input = parse::parse(&mut line?).unwrap_or_default();
        let reply = if let Some(pin) = plan {
            comparison::check(&input, pin).reply()
        } else {
            match learning::check(&input) {
                Ok(id) => json!({"error":null, "accepted":lock::hex(&id)}),
                Err(e) => json!({"error":e, "accepted":null}),
            }
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
