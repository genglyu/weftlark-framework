//! One complete Recovery 1 history per line.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::recovery;

fn main() -> io::Result<()> {
    if std::env::args_os().nth(1).is_some() {
        eprintln!("usage: weftlark-recovery");
        std::process::exit(2);
    }
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", recovery::reply(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
