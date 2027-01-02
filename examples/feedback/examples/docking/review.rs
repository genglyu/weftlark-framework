//! The host binds its own in-memory runs before any decisions are read.
//! The --check projection is only for independent protocol tests.
use std::io::{self, BufRead};
use weftlark::{Grade, Id};
use weftlark_supervision::cross_review::{
    Decision, Outcome, Plan, Report, Split, Trace, Trial, Version,
};

const GRADES: [Grade; 3] = [Grade::Pass, Grade::Fail, Grade::Unknown];

pub fn id(name: &str) -> Id {
    Id::new(name).expect("short local token")
}

/// Index by launch order, not by a result or a sensor value.
pub fn roster(n: usize) -> Vec<Id> {
    (0..n).map(|i| id(&format!("s{i:020}"))).collect()
}

pub fn plan<'a>(name: &str, split: Split, starts: &'a [Id], versions: [usize; 2]) -> Plan<'a> {
    Plan {
        id: id(&format!("{name}.{}.{}", versions[0], versions[1])),
        split,
        starts,
        actions: versions.map(|i| id(&format!("actor.{i}"))),
        verifiers: versions.map(|i| id(&format!("judge.{i}"))),
    }
}

pub fn trace(plan: &Plan<'_>, start: Id, side: usize) -> Trace {
    Trace {
        plan: plan.id,
        split: plan.split,
        start,
        action: plan.actions[side],
        run: plan.actions[side], // one run per action within this start
    }
}

fn projection(report: &Report) -> String {
    let mut counts = Vec::with_capacity(135);
    for action in [Version::Baseline, Version::Candidate] {
        for truth in GRADES {
            for old in GRADES {
                for new in GRADES {
                    counts.push(report.decisions(action, truth, old, new).to_string());
                }
            }
        }
    }
    let outcomes = GRADES.map(|truth| GRADES.map(|verdict| Outcome { truth, verdict }));
    for &old in outcomes.iter().flatten() {
        for &new in outcomes.iter().flatten() {
            counts.push(report.transitions(old, new).to_string());
        }
    }
    counts.join(" ")
}

pub fn check() -> io::Result<()> {
    for line in io::stdin().lock().lines() {
        let line = line?;
        let rows = line.split_ascii_whitespace().collect::<Vec<_>>();
        let starts = roster(rows.len());
        let plan = plan("fixture", Split::Practice, &starts, [0, 1]);
        let mut pairs = Vec::with_capacity(rows.len());
        for (row, &start) in rows.into_iter().zip(&starts) {
            let values = row
                .bytes()
                .map(|c| match c {
                    b'p' => Some(Grade::Pass),
                    b'f' => Some(Grade::Fail),
                    b'u' => Some(Grade::Unknown),
                    _ => None,
                })
                .collect::<Option<Vec<_>>>()
                .filter(|v| v.len() == 6)
                .ok_or_else(|| io::Error::other("expected six grades"))?;
            pairs.push([0, 1].map(|side| {
                let trace = trace(&plan, start, side);
                Trial {
                    trace,
                    truth: values[side * 3],
                    decisions: [0, 1].map(|j| Decision {
                        trace,
                        verifier: plan.verifiers[j],
                        verdict: values[side * 3 + j + 1],
                    }),
                }
            }));
        }
        let report = plan
            .compare(pairs)
            .map_err(|e| io::Error::other(format!("{e:?}")))?;
        println!("{}", projection(&report));
    }
    Ok(())
}
