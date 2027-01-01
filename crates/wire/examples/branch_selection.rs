//! JSON Lines adapter for the optional practice example in BRANCHES.md.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, Write};
use weftlark_wire::{collective::branches, parse};

fn main() -> io::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let check = match (args.next(), args.next()) {
        (None, None) => branches::review,
        (Some(arg), None) if arg == "--series" => branches::review_series,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "usage: branch_selection [--series]",
            ));
        }
    };
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let packet = parse::parse(&mut line?).unwrap_or_default();
        writeln!(out, "{}", check(&packet))?;
        out.flush()?;
    }
    Ok(())
}
