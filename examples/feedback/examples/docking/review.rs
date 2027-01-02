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

pub fn projection(report: &Report) -> String {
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

pub fn observation(report: &Report) -> String {
    let mut cells = Vec::with_capacity(18);
    for truth in [Grade::Pass, Grade::Fail] {
        for verifier in GRADES {
            for action in GRADES {
                cells.push(report.resolved(truth, verifier, action).to_string());
            }
        }
    }
    cells.join(" ")
}

pub fn check(project: fn(&Report) -> String) -> io::Result<()> {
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
        println!("{}", project(&report));
    }
    Ok(())
}

/// Compact independent test projection only. A real receiver must establish
/// these bindings, relative phases and surviving explanations from originals.
pub fn check_window() -> io::Result<()> {
    use weftlark_supervision::evidence_window::{Binding, Consensus, Report, Slot, Window};
    let binding = |run: &str| Binding {
        plan: id("fixture"),
        run: id(run),
        source: id("sensor"),
        calibration: id("zero"),
        clock: id("clock"),
    };
    let slots = [10, 20].map(|from_ns| Slot {
        from_ns,
        through_ns: from_ns + 2,
        phase: id("after"),
    });
    let plan = Window {
        binding: binding("ok"),
        slots: &slots,
        deadline_ns: 25,
    };
    let invalid = || io::Error::other("invalid window projection");
    let number = |s: &str| s.parse::<u64>().map_err(|_| invalid());
    let stale = binding("old");
    let report = |s: &str| -> io::Result<Report<'_, ()>> {
        match s.split(',').collect::<Vec<_>>().as_slice() {
            ["miss"] => Ok(Report::Miss),
            ["skip"] => Ok(Report::Skip),
            [key, seq, phase, low, high, ready] => Ok(Report::Sample {
                binding: match *key {
                    "ok" => &plan.binding,
                    "old" => &stale,
                    _ => return Err(invalid()),
                },
                seq: number(seq)?,
                phase: id(phase),
                low_ns: number(low)?,
                high_ns: number(high)?,
                ready_ns: number(ready)?,
                value: (),
            }),
            _ => Err(invalid()),
        }
    };
    for line in io::stdin().lock().lines() {
        let line = line?;
        let fields = line.split_ascii_whitespace().collect::<Vec<_>>();
        let [key, now, a, b, grades] = fields.as_slice() else {
            return Err(invalid());
        };
        let current = (*key != "none").then(|| binding(key));
        let reports = [report(a)?, report(b)?];
        let checked = match plan.review(current, number(now)?, &reports) {
            Ok(checked) => checked,
            Err(e) => {
                println!("{}", format!("{e:?}").to_ascii_lowercase());
                continue;
            }
        };
        let mut votes = Consensus::default();
        if *grades != "-" {
            for c in grades.bytes() {
                votes.include(match c {
                    b'p' => Grade::Pass,
                    b'f' => Grade::Fail,
                    b'u' => Grade::Unknown,
                    _ => return Err(invalid()),
                });
            }
        }
        let result = match votes.result() {
            Ok(Grade::Pass) => "pass",
            Ok(Grade::Fail) => "fail",
            Ok(Grade::Unknown) => "unknown",
            Err(_) => "conflict",
        };
        println!("{} {} {result}", checked.attempts, checked.valid);
    }
    Ok(())
}
