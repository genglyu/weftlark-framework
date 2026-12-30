//! Review one assistance history, matching branch or local archive per line.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::visibility;

fn main() -> io::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let review = match (args.next(), args.next()) {
        (None, None) => visibility::reply,
        (Some(flag), None) if flag == "--view" => visibility::reply_view,
        (Some(flag), None) if flag == "--origins" => visibility::reply_origins,
        _ => {
            eprintln!("usage: weftlark-visibility [--view | --origins]");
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
