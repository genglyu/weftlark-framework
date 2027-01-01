//! An independent evaluator for the depot experiment. Input includes private
//! length k. Only the evaluator may use this entry point, never the author.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use std::io::{self, BufRead, Write};
use weftlark::Grade;
use weftlark_grove::abstraction::Objective;
use weftlark_grove::{Agenda, Limits, Stamp, World, simulate};
use weftlark_wire::parse::parse;

const LANES: [&str; 3] = ["A", "B", "C"];

struct Lane {
    distance: u64,
    busy: Vec<u64>,
}

impl Lane {
    fn read(v: &Value) -> Option<Self> {
        let distance = v["distance"].as_u64().filter(|n| (2..=8).contains(n))?;
        let schedule = v["reserved"].as_array().filter(|s| s.len() == 16)?;
        let mut busy = Vec::new();
        for (i, cell) in schedule.iter().enumerate() {
            match cell.as_u64()? {
                0 => (),
                1 => busy.push(i as u64 + 1),
                _ => return None,
            }
        }
        Some(Self { distance, busy })
    }
}

enum Event {
    Choose,
    Gate(usize),
    Delivered,
}

struct Depot<'a> {
    lanes: &'a [Lane],
    cells: u64,
}

impl World for Depot<'_> {
    type Event = Event;
    type View = ();
    type Action = usize;
    type Output = u64;

    fn start(&mut self, q: &mut Agenda<Event>) {
        q.at(0, 0, Event::Choose);
    }

    fn observe(&self, _: Stamp, event: &Event) -> Option<()> {
        matches!(event, Event::Choose).then_some(())
    }

    fn step(&mut self, event: Event, action: Option<usize>, q: &mut Agenda<Event>) -> Option<u64> {
        match event {
            Event::Choose => {
                let i = action?;
                q.after(self.lanes.get(i)?.distance, 0, Event::Gate(i));
            }
            Event::Gate(i) => {
                let start = q.tick();
                // Jump past the last reservation which intersects this attempt.
                // No intermediate start can finish its full handoff before it.
                let conflict = self.lanes[i]
                    .busy
                    .iter()
                    .rev()
                    .find(|&&t| t >= start && t - start < self.cells);
                if let Some(&t) = conflict {
                    q.at(t + 1, 0, Event::Gate(i));
                } else {
                    q.after(self.cells - 1, 1, Event::Delivered);
                }
            }
            Event::Delivered => return Some(q.tick()),
        }
        None
    }
}

fn evaluate(raw: Value, with_grades: bool) -> Option<Value> {
    if raw.as_object()?.len() != 2 {
        return None;
    }
    let cells = raw.get("k")?.as_u64().filter(|&n| n == 1 || n == 2)?;
    let snapshot = raw.get("observation")?.get("lanes")?;
    let lanes: Vec<Lane> = LANES
        .iter()
        .map(|name| Lane::read(snapshot.get(name)?))
        .collect::<Option<_>>()?;
    // Empty after tick 16. At most sixteen distinct conflicting reservations.
    let limits = Limits {
        through: 18,
        events: 19,
        pending: 1,
    };
    let times: [_; LANES.len()] = std::array::from_fn(|i| {
        simulate(
            Depot {
                lanes: &lanes,
                cells,
            },
            limits,
            |()| i,
        )
        .outcome
        .ok()
    });
    if !with_grades {
        return Some(json!(times));
    }
    let grade = |objective: Objective<u64>| {
        objective
            .grades(&times)
            .into_iter()
            .map(|g| match g {
                Grade::Pass => "pass",
                Grade::Fail => "fail",
                Grade::Unknown => "unknown",
            })
            .collect::<Vec<_>>()
    };
    Some(
        json!({"times":times, "first":grade(Objective::FirstMinimum),
        "tie":grade(Objective::AnyMinimum), "by.8":grade(Objective::AtMost(8)),
        "by.18":grade(Objective::AtMost(18))}),
    )
}

fn main() -> io::Result<()> {
    let with_grades = match std::env::args().skip(1).collect::<Vec<_>>().as_slice() {
        [] => false,
        [flag] if flag == "--grades" => true,
        _ => {
            eprintln!("usage: depot [--grades]");
            std::process::exit(2);
        }
    };
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().split(b'\n') {
        let result = parse(&mut line?)
            .and_then(|x| evaluate(x, with_grades))
            .unwrap_or(Value::Null);
        writeln!(out, "{result}")?;
        out.flush()?;
    }
    Ok(())
}
