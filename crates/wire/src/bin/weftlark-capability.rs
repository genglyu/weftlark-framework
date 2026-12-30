//! Offline Capability 1 adapter, one independent catalog per line.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::capability;

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", capability::reply(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
