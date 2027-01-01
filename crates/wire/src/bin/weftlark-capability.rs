//! Offline Capability 1 adapter, one independent catalog per line.
#![forbid(unsafe_code)]
use std::io::{self, BufRead, Write};
use weftlark_wire::{capability, parse};

fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let mode = match args.as_slice() {
        [] => None,
        [flag, policy] if flag == "--revision" => Some((policy, None)),
        [flag, revision, scope] if flag == "--match" => Some((revision, Some(scope))),
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "usage: weftlark-capability [--revision POLICY_ID | --match REVISION_ID SCOPE_ID]",
            ));
        }
    };
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let mut bytes = line?;
        let result = match mode {
            None => capability::reply(&mut bytes),
            Some((pin, scope)) => {
                let input = parse::parse(&mut bytes).unwrap_or_default();
                match scope {
                    None => capability::set::review(&input, pin),
                    Some(scope) => capability::set::match_reply(&input, pin, scope),
                }
            }
        };
        writeln!(out, "{result}")?;
        out.flush()?;
    }
    Ok(())
}
