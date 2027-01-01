use grove_crossing::{Verdict, batch};

#[cfg(feature = "view")]
fn interactive(watch: bool) {
    use grove_crossing::ui::MAX_INPUT;
    use std::io::{self, BufRead, Read, Write};
    let start = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let mut desk =
        grove_crossing::ui::Desk::new(&format!("local.{}.{start}", std::process::id()), watch)
            .unwrap();
    let mut out = io::stdout().lock();
    writeln!(out, "{}", desk.publish()).unwrap();
    out.flush().unwrap();
    let mut input = io::stdin().lock();
    let mut line = Vec::new();
    loop {
        line.clear();
        let n = input
            .by_ref()
            .take(MAX_INPUT as u64 + 1)
            .read_until(b'\n', &mut line)
            .unwrap();
        if n == 0 {
            break;
        }
        if line.last() == Some(&b'\n') {
            line.pop();
        } else if n > MAX_INPUT {
            input.skip_until(b'\n').unwrap();
        }
        writeln!(out, "{}", desk.receive(&line)).unwrap();
        out.flush().unwrap();
    }
}

fn main() {
    match std::env::args().nth(1).as_deref() {
        None | Some("--batch") => {}
        #[cfg(feature = "view")]
        Some("--stdio") => return interactive(false),
        #[cfg(feature = "view")]
        Some("--watch") => return interactive(true),
        _ => {
            eprintln!("use --batch, or enable feature view for --stdio / --watch");
            std::process::exit(2);
        }
    }
    println!("lesson,lane,strategy,tick,on_time");
    for (lesson, lane, policy, outcome) in batch() {
        let Verdict::Delivered { state, on_time } = outcome else {
            panic!("policy error")
        };
        println!("{lesson:?},{lane:?},{policy:?},{},{on_time}", state.tick);
    }
}
