//! Deliberation 1 test projections. No device, clock or evidence authority.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, Write};
use weftlark::{Grade, Id, MAX_TIME};
use weftlark_supervision::deliberation::*;

fn number(s: &str) -> Option<u64> {
    if (s.starts_with('0') && s.len() > 1) || !s.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    s.parse().ok().filter(|n| *n <= MAX_TIME)
}

fn grade(b: u8) -> Option<Grade> {
    Some(match b {
        b'p' => Grade::Pass,
        b'f' => Grade::Fail,
        b'u' => Grade::Unknown,
        _ => return None,
    })
}

fn trial(row: &str, run: usize, optional_calls: u32) -> Option<Trial> {
    let &[physical, verdict, exit] = row.as_bytes() else {
        return None;
    };
    Some(Trial {
        pair: Id::handle(0),
        run: Id::handle(run),
        optional_calls,
        required_calls: 0,
        physical: grade(physical)?,
        verdict: grade(verdict)?,
        exit: grade(exit)?,
    })
}

fn comparison(count: &str, on: &str, off: &str) -> Option<String> {
    let main = trial(on, 1, number(count)?.try_into().ok()?)?;
    let disabled = if off == "-" {
        None
    } else {
        Some(trial(off, 2, 0)?)
    };
    let c = main.compare(disabled).ok()?;
    Some(format!("{:?} {:?} {:?}", c.physical, c.confirmation, c.exit).to_ascii_lowercase())
}

fn parse_check(key: Key, now_ns: u64, s: &str) -> Option<Check> {
    let window = match s {
        "!" | "?" | "x" => None,
        _ => {
            let v = s.split(',').map(number).collect::<Option<Vec<_>>>()?;
            let &[reply_before_ns, a, b, c, d, e, f] = v.as_slice() else {
                return None;
            };
            let reserve = |before_ns, reserve_ns| Reserve {
                before_ns,
                reserve_ns,
            };
            Some(Window {
                reply_before_ns,
                effect: reserve(a, b),
                completion: reserve(c, d),
                fallback: reserve(e, f),
            })
        }
    };
    Some(Check {
        current: (s != "x").then_some(key),
        now_ns,
        required: s == "!",
        window,
    })
}

fn proposal(s: &str) -> Option<Option<Candidate>> {
    if s == "-" {
        return Some(None);
    }
    let &[id, g] = s.as_bytes() else { return None };
    Some(Some(Candidate {
        program: match id {
            b'i' => Id::handle(1),
            b'a' => Id::handle(2),
            _ => return None,
        },
        record: Id::handle(3),
        feasible: grade(g)?,
    }))
}

fn render(decision: Decision, methods: &[Method]) -> String {
    match decision {
        Decision::Required => "required".into(),
        Decision::Offer(p) if p == Id::handle(1) => "offer/i".into(),
        Decision::Offer(_) => "offer/a".into(),
        Decision::Ask(t) | Decision::Wait(t) => {
            let name = if matches!(decision, Decision::Ask(_)) {
                "ask"
            } else {
                "wait"
            };
            let i = methods.iter().position(|m| m.id == t.method).unwrap() + 1;
            format!("{name}/{i}/{}", t.until_ns)
        }
        Decision::Stop(reason) => format!("{reason:?}").to_ascii_lowercase(),
    }
}

fn parts(s: &str) -> Option<(u64, &str, &str)> {
    let mut it = s.split('/');
    let result = (number(it.next()?)?, it.next()?, it.next()?);
    it.next().is_none().then_some(result)
}

fn session(signals: &str, slots: &str, start: &str, updates: &[&str]) -> Option<String> {
    let &[track, progress] = signals.as_bytes() else {
        return None;
    };
    let evidence = Evidence {
        tracking: grade(track)?,
        progress: grade(progress)?,
        record: Id::handle(4),
    };
    let key = Key {
        question: Id::handle(5),
        snapshot: Id::handle(6),
        epoch: Id::handle(7),
        clock: Id::handle(8),
        roster: Id::handle(9),
    };
    let mut methods = Vec::new();
    if slots != "-" {
        for s in slots.split(',') {
            methods.push(Method {
                id: Id::handle(methods.len() + 10),
                slice_ns: if s == "?" { None } else { Some(number(s)?) },
            });
        }
    }
    let plan = Plan {
        key,
        incumbent: Id::handle(1),
        evidence,
        methods: &methods,
    };
    let (at, limits, local) = parts(start)?;
    let (mut round, mut decision) = plan.open(parse_check(key, at, limits)?, proposal(local)?);
    let mut out = vec![
        format!("{:?}", evidence.signal()).to_ascii_lowercase(),
        render(decision, &methods),
    ];
    for s in updates {
        let (at, w, item) = parts(s)?;
        let check = parse_check(key, at, if w == "=" { limits } else { w })?;
        let ticket = match decision {
            Decision::Ask(t) | Decision::Wait(t) => t,
            // Still check the entire line after closure.
            _ => {
                if !matches!(item, "." | "~") {
                    proposal(item)?;
                }
                decision = round.advance(check, Event::Poll);
                out.push(render(decision, &methods));
                continue;
            }
        };
        let event = match item {
            "." => Event::Poll,
            "~" => Event::Returned(
                &Ticket {
                    method: Id::handle(0),
                    ..ticket
                },
                None,
            ),
            _ => Event::Returned(&ticket, proposal(item)?),
        };
        decision = round.advance(check, event);
        out.push(render(decision, &methods));
    }
    Some(out.join(" "))
}

fn main() -> io::Result<()> {
    let mut writer = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let line = line?;
        let fields: Vec<_> = line.split([' ', '\t']).filter(|s| !s.is_empty()).collect();
        let reply = match fields.as_slice() {
            ["D", signal, methods, start, rest @ ..] => session(signal, methods, start, rest),
            ["A", calls, on, off] => comparison(calls, on, off),
            _ => None,
        };
        writeln!(writer, "{}", reply.as_deref().unwrap_or("syntax"))?;
        writer.flush()?;
    }
    Ok(())
}
