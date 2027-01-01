//! Review one offline identification transcript per line.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::identification;

fn main() -> io::Result<()> {
    if std::env::args_os().nth(1).is_some() {
        eprintln!("usage: weftlark-identify");
        std::process::exit(2);
    }
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", identification::reply(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
