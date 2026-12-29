//! JSON Lines adapter for Residual 1.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let result = match weftlark_wire::residual::evaluate(&mut line?) {
            Ok((s, r)) => json!({"error":null,"state":s,"reason":r}),
            Err(e) => json!({"error":e,"state":null,"reason":null}),
        };
        writeln!(out, "{result}")?;
        out.flush()?;
    }
    Ok(())
}
