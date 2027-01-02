//! Terminal inspection of a rack with no remaining action candidates.
//! Default: five offline cases. --check: synthetic Completion 1 test adapter.
use std::io::{self, BufRead};
use weftlark::{Grade, Id, Key, Stamp};
use weftlark_supervision::{
    Basis, Claim, Completion, CompletionReport, Finding, Inventory, Reading, Sources, TargetScope,
};

const NOW: u64 = 12;

fn id(s: &str) -> Id {
    Id::new(s).expect("short example token")
}

fn sources(sensor: &str, zero: &str) -> Sources<'static> {
    Sources {
        sensor: id(sensor),
        calibration: id(zero),
        other_roots: Some(&[]),
    }
}

// One isolated run per call. Each slot in the input is an obligation,
// including hidden and skipped tubes. Never derive this list from detections.
fn inspect(mode: &str, slots: &[&str], cover: &str) -> Result<CompletionReport, &'static str> {
    let scope = match mode {
        "named" if cover == "none" => TargetScope::Named,
        "survey" | "allow_empty" => TargetScope::Survey {
            allow_empty: mode == "allow_empty",
        },
        _ => return Err("invalid scope"),
    };
    let subjects: Vec<_> = (0..slots.len())
        .map(|i| id(&format!("tube.{i:020}")))
        .collect();
    let claim = Claim {
        run: id("rack.sim"),
        key: Key {
            resource: id("arm"),
            task: id("load"),
            generation: 1,
        },
        goal: id("rack"),
        criterion: id("seated.v1"),
        subject: id("order.snapshot"),
        quantity: id("seated"),
        unit: id("bool"),
        proof: 1,
        stamp: Stamp {
            clock: id("sim"),
            context: id("bench"),
            sampled_ns: 10,
            error_ns: 1,
        },
    };
    let order = Completion::new(claim, scope, &subjects, 10).map_err(|_| "invalid roster")?;
    let control = sources("wrist", "wrist.zero");
    let independent = sources("station", "station.zero");
    let shared = sources("station", "wrist.zero");

    // Stand-ins for independently opened records. A real adapter checks
    // the raw capture and provenance before producing each finding.
    let mut findings = Vec::new();
    for (&subject, &state) in subjects.iter().zip(slots) {
        let grade = match state {
            "missing" => continue,
            "unknown" => Grade::Unknown,
            "fail" => Grade::Fail,
            "pass" | "expired" | "wrong" | "shared" => Grade::Pass,
            _ => return Err("invalid observation"),
        };
        findings.push(Reading {
            claim: if state == "wrong" {
                Claim {
                    quantity: id("visible"),
                    ..claim
                }
            } else {
                claim
            },
            capture: id("rack.frame"),
            sources: if state == "shared" {
                shared
            } else {
                independent
            },
            value: Finding {
                subject,
                grade,
                until_ns: if state == "expired" { NOW } else { NOW + 1 },
            },
        });
    }
    let other = [id("other.tube")];
    let inventory = match cover {
        "none" => None,
        "complete" | "different" | "expired" | "shared" => Some(Reading {
            claim,
            capture: id("survey.frame"),
            sources: if cover == "shared" {
                shared
            } else {
                independent
            },
            value: Inventory {
                subjects: if cover == "different" {
                    &other
                } else {
                    &subjects
                },
                until_ns: if cover == "expired" { NOW } else { NOW + 1 },
            },
        }),
        _ => return Err("invalid coverage"),
    };
    order
        .review(NOW, control, &findings, inventory.as_ref())
        .map_err(|_| "invalid snapshot")
}

fn reply(report: CompletionReport) {
    let target = match report.target {
        Grade::Pass => "pass",
        Grade::Fail => "fail",
        Grade::Unknown => "unknown",
    };
    let basis = match report.basis {
        Basis::Named => "named",
        Basis::Confirmed => "confirmed",
        Basis::Unproved => "unproved",
    };
    println!(
        "{target}\t{basis}\t{}\t{}\t{}",
        report.passed, report.failed, report.unknown
    );
}

fn main() -> Result<(), &'static str> {
    match std::env::args().nth(1).as_deref() {
        None => {
            println!("case\ttarget\tbasis\tpassed\tfailed\tunknown");
            for (case, last) in [
                ("in_rack", "pass"),
                ("occluded", "missing"),
                ("skipped", "unknown"),
                ("slipped", "fail"),
                ("stale", "expired"),
            ] {
                print!("{case}\t");
                reply(inspect("named", &["pass", "pass", last], "none")?);
            }
        }
        Some("--check") => {
            for line in io::stdin().lock().lines() {
                let line = line.map_err(|_| "read failed")?;
                let fields: Vec<_> = line.split('\t').collect();
                let [mode, data, cover] = fields.as_slice() else {
                    return Err("expected three fields");
                };
                let slots = if *data == "-" {
                    Vec::new()
                } else {
                    data.split(',').collect()
                };
                reply(inspect(mode, &slots, cover)?);
            }
        }
        _ => return Err("usage: completion [--check]"),
    }
    Ok(())
}
