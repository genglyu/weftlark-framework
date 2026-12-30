//! Offline history review. Choose the expected input before reading a record.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::usage;

fn main() -> io::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let review = match (args.next(), args.next()) {
        (None, None) => usage::reply,
        (Some(flag), None) if flag == "--use2" => usage::reply_v2,
        (Some(flag), None) if flag == "--use2-starts" => usage::reply_starts,
        _ => {
            eprintln!("usage: weftlark-use [--use2 | --use2-starts]");
            std::process::exit(2);
        }
    };
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        writeln!(out, "{}", review(&mut line?))?;
        out.flush()?;
    }
    Ok(())
}
