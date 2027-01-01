//! Offline examples in protocol/examples/learning/branches.md, protocol/examples/learning/achievement.md, protocol/examples/learning/coverage.md and protocol/examples/learning/exchange.md.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, Write};
use weftlark_wire::{
    collective::{achievement, branches, coverage, exchange},
    parse,
};

fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let check: Box<dyn Fn(&serde_json::Value) -> serde_json::Value> = match args.as_slice() {
        [] => Box::new(branches::review),
        [arg] if arg == "--series" => Box::new(branches::review_series),
        [arg] if arg == "--achievement" => Box::new(achievement::review),
        [arg] if arg == "--coverage" => Box::new(coverage::review),
        [arg, pin] if arg == "--exchange" => {
            let expected = pin.to_str().unwrap_or_default();
            Box::new(move |packet| exchange::review(packet, expected))
        }
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "usage: branch_selection [--series | --achievement | --coverage | --exchange PLAN_DIGEST]",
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
