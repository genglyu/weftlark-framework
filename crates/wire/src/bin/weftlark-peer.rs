//! Review a complete offline peer observation archive per line. No devices.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::peer;

fn main() -> io::Result<()> {
    if std::env::args_os().len() != 1 {
        eprintln!("usage: weftlark-peer");
        std::process::exit(2);
    }
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", peer::reply(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
