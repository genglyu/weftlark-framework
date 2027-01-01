//! Review one offline routine transcript per line.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::routine;

fn main() -> io::Result<()> {
    if std::env::args_os().nth(1).is_some() {
        eprintln!("usage: weftlark-routine");
        std::process::exit(2);
    }
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", routine::reply(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
