//! Compact test projection of Model Revision 1. The projection supplies
//! already authenticated identities. It cannot verify an outside world.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, Write};
use weftlark::{
    Grade, Id,
    sensor_view::{Binding, Reading},
};
use weftlark_supervision::model_revision::*;

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}

fn code(e: Refusal) -> String {
    format!("{e:?}").to_ascii_lowercase()
}

fn access(fields: &[&str]) -> Option<String> {
    let [
        mode,
        limit,
        cut,
        until,
        first,
        last,
        channels,
        frames,
        ops @ ..,
    ] = fields
    else {
        return None;
    };
    let source = Binding {
        run: id("run"),
        view: id("view"),
        epoch: id("epoch"),
        clock: id("clock"),
    };
    let key = Key {
        question: id("question"),
        model: id("model"),
        snapshot: id("snapshot"),
        source,
    };
    let names = channels
        .split(',')
        .map(|s| Id::new(s).ok())
        .collect::<Option<Vec<_>>>()?;
    let plan = Plan {
        key,
        channels: &names,
        first: first.parse().ok()?,
        last: last.parse().ok()?,
        cut_ns: cut.parse().ok()?,
        until_ns: until.parse().ok()?,
        limit: limit.parse().ok()?,
        masked: match *mode {
            "live" => false,
            "mask" => true,
            _ => return None,
        },
    };
    let mut archive = Vec::new();
    for frame in frames.split(',') {
        let mut parts = frame.split(':');
        let seq = parts.next()?.parse().ok()?;
        let sampled = parts.next()?.parse().ok()?;
        let ready = parts.next()?.parse().ok()?;
        let mut values = Vec::new();
        for (i, field) in parts.enumerate() {
            let value = if field == "_" {
                None
            } else {
                Some(field.parse().ok()?)
            };
            values.push(Reading {
                name: names.get(i).copied().unwrap_or_default(),
                value,
            });
        }
        archive.push((seq, sampled, ready, values));
    }
    let rows: Vec<_> = archive
        .iter()
        .map(|(s, t, r, v)| Frame {
            seq: *s,
            sampled_ns: *t,
            ready_ns: *r,
            readings: v,
        })
        .collect();
    let mut stream = Window::open(
        plan,
        History {
            source,
            snapshot: key.snapshot,
            frames: &rows,
        },
    );
    let mut result = vec![match &stream {
        Ok(_) => "ok".into(),
        Err(e) => code(*e),
    }];
    for op in ops {
        let Ok(window) = &mut stream else {
            result.push("closed".into());
            continue;
        };
        let current = (!op.starts_with('!')).then_some(key);
        let mut parts = op.strip_prefix('!').unwrap_or(op).split(':');
        let now = parts.next()?.parse().ok()?;
        let reply = match parts.next() {
            None => window
                .finish(current, now)
                .map(|c| format!("end:{}:{}", c.queries, c.delivered)),
            Some(channel) => {
                let seq = parts.next()?.parse().ok()?;
                if parts.next().is_some() {
                    return None;
                }
                window
                    .read(current, now, Id::new(channel).ok()?, seq)
                    .map(|v| v.map_or_else(|| "_".into(), |n| n.to_string()))
            }
        };
        result.push(reply.unwrap_or_else(code));
    }
    Some(result.join(" "))
}

fn grade(value: u8) -> Option<Grade> {
    match value {
        b'p' => Some(Grade::Pass),
        b'f' => Some(Grade::Fail),
        b'u' => Some(Grade::Unknown),
        _ => None,
    }
}

// The local study also supplies actual opportunity, delivery and path
// equivalence. The protocol's T fixture supplies only the six grades.
fn compare(fields: &[&str], measured: bool) -> Option<String> {
    let starts: Vec<_> = (0..fields.len())
        .map(|i| id(&format!("s{i:020}")))
        .collect();
    let study = Study {
        id: id("study"),
        baseline: id("old"),
        revised: id("new"),
        starts: &starts,
    };
    let mut triples = Vec::new();
    for (&start, record) in starts.iter().zip(fields) {
        let mut parts = record.split(':');
        let &[bt, bv, mt, mv, nt, nv] = parts.next()?.as_bytes() else {
            return None;
        };
        let mut trial = |arm: Arm, t, v| -> Option<Trial> {
            let run = match arm {
                Arm::Baseline => id("b"),
                Arm::Masked => id("m"),
                Arm::Revised => id("n"),
            };
            let (calls, queries, delivered, path) = if measured {
                (
                    parts.next()?.parse().ok()?,
                    parts.next()?.parse().ok()?,
                    parts.next()?.parse().ok()?,
                    Id::new(parts.next()?).ok()?,
                )
            } else {
                (
                    1,
                    u32::from(arm != Arm::Baseline),
                    u32::from(arm == Arm::Revised),
                    run,
                )
            };
            Some(Trial {
                study: study.id,
                start,
                arm,
                model: if arm == Arm::Baseline {
                    study.baseline
                } else {
                    study.revised
                },
                run,
                first_call: (calls != 0).then(|| id("prefix")),
                calls,
                reads: Counts { queries, delivered },
                outcome: Outcome {
                    path,
                    truth: grade(t)?,
                    verdict: grade(v)?,
                },
            })
        };
        triples.push([
            trial(Arm::Baseline, bt, bv)?,
            trial(Arm::Masked, mt, mv)?,
            trial(Arm::Revised, nt, nv)?,
        ]);
        if parts.next().is_some() {
            return None;
        }
    }
    let report = study.compare(triples).ok()?;
    let mut numbers = report.confirmations.to_vec();
    for c in [
        report.overall,
        report.masked_change,
        report.added_information,
    ] {
        numbers.extend([
            c.rescued,
            c.regressed,
            c.newly_confirmed,
            c.lost_confirmation,
            c.truth_unknown,
        ]);
    }
    let grades = [Grade::Pass, Grade::Fail, Grade::Unknown];
    for arm in [Arm::Baseline, Arm::Masked, Arm::Revised] {
        for t in grades {
            for v in grades {
                numbers.push(report.count(arm, t, v));
            }
        }
    }
    if measured {
        numbers.push(report.not_called);
    }
    Some(
        numbers
            .iter()
            .map(usize::to_string)
            .collect::<Vec<_>>()
            .join(" "),
    )
}

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let line = line?;
        let mut fields = line.split_ascii_whitespace();
        let reply = match fields.next() {
            Some("W") => access(&fields.collect::<Vec<_>>()),
            Some("T") => compare(&fields.collect::<Vec<_>>(), false),
            Some("R") => compare(&fields.collect::<Vec<_>>(), true),
            _ => None,
        };
        writeln!(out, "{}", reply.as_deref().unwrap_or("syntax"))?;
        out.flush()?;
    }
    Ok(())
}
