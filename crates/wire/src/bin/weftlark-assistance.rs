//! One read-only assistance archive per line. No device access.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::assistance;

fn main() -> io::Result<()> {
    if std::env::args_os().len() != 1 {
        eprintln!("usage: weftlark-assistance");
        std::process::exit(2);
    }
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", assistance::reply(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
