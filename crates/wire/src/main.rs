//! One independent Lock 1 preflight per line. Never opens a resource.
#![forbid(unsafe_code)]
use serde_json::json;
use std::io::{self, BufRead, Write};
use weftlark_wire::{lock, parse};

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let record = parse::parse(&mut line?).ok_or(lock::Failure::InvalidLock);
        let reply = match record
            .and_then(|v| lock::preflight(&v, &mut weftlark_wire::Names::default()))
        {
            Ok(i) => {
                json!({"error":null, "release_id":lock::hex(&i.release_id), "binding_id":lock::hex(&i.binding_id)})
            }
            Err(e) => json!({"error":e.as_str(),"release_id":null,"binding_id":null}),
        };
        writeln!(out, "{reply}")?;
        out.flush()?;
    }
    Ok(())
}
