//! Offline Membership 1 history review.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::membership;

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", membership::reply(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
