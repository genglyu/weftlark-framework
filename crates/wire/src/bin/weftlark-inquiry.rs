//! Review one batch, one consecutive series or one station link per line.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::inquiry;

fn main() -> io::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let review = match (args.next(), args.next()) {
        (None, None) => inquiry::reply,
        (Some(flag), None) if flag == "--series" => inquiry::reply_series,
        (Some(flag), None) if flag == "--station" => inquiry::reply_station,
        _ => {
            eprintln!("usage: weftlark-inquiry [--series | --station]");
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
