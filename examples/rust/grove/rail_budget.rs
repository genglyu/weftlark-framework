//! One push becomes a joint (completion tick, help requests) event. Compare
//! post-run scoring budgets only. No controller, physics engine or write path.
#![forbid(unsafe_code)]
use serde_json::json;
use std::path::Path;
use weftlark::Grade;
use weftlark_grove::empirical::{Model, Outcome, Sample, Tally};
use weftlark_wire::lock::{hash, hex};

const MANIFEST: &str = "41053d2705908717ac9c5661f1379a39104fb96bc9aa5991b68181d724ab53d9";
const TRIALS: &str = "9d2056f2749215d6b3b4ef851926e0686d618e774a62326dce9d7725b6f1a4cd";
const FIT: std::ops::RangeInclusive<u32> = 2026122901..=2026122908;
const TICK_MS: u64 = 10;
const BUDGETS: [(u64, u32); 5] = [(1500, 0), (1500, 4), (1500, 5), (1500, 6), (1900, 6)];

fn checked(path: &Path, expected: &str) -> Result<String, String> {
    let data = std::fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
    if hex(&hash(data.as_bytes())) != expected {
        return Err(format!("unexpected archive: {}", path.display()));
    }
    Ok(data)
}

// The pinned manifest fixes the skill, body, clock, rubric and batch. The
// selected case fixes the procedure AND the experimental resistance group.
#[derive(Clone, Copy, PartialEq, Eq)]
struct Scope {
    manifest: &'static str,
    engine: &'static str,
    step_ns: &'static str,
    case: &'static str,
}

fn fit(csv: &str, scope: Scope) -> Model<Scope, u32, u32> {
    // Specific to the exact unquoted CSV above. No general CSV import.
    let rows = csv.lines().skip(1).filter_map(|line| {
        let f: Vec<_> = line.split(',').collect();
        if f[1] != scope.engine || f[2] != scope.case || f[4] != scope.step_ns {
            return None;
        }
        let root = f[3].parse().expect("seed");
        if !FIT.contains(&root) {
            return None;
        }
        let outcome = match &f[15..21] {
            ["success", "finished", "closed", "pass", "pass", "pass"] => {
                let ms: u64 = f[26].parse().expect("duration_ms");
                assert_eq!(ms % TICK_MS, 0);
                Outcome::Completed {
                    ticks: ms / TICK_MS,
                    value: f[21].parse().expect("requests"),
                }
            }
            ["failure", ..] => Outcome::Failed,
            _ => Outcome::Unknown,
        };
        Some(Sample {
            scope,
            root,
            outcome,
        })
    });
    Model::fit(scope, FIT, rows).expect("complete calibration cohort")
}

fn counts(t: Tally) -> [usize; 3] {
    [t.passed, t.failed, t.unknown]
}

fn main() -> Result<(), String> {
    let mut args = std::env::args_os().skip(1);
    let dir = args
        .next()
        .ok_or("expected path to the rail manifest and trial table")?;
    if args.next().is_some() {
        return Err("expected a single archive directory".into());
    }
    let dir = Path::new(&dir);
    checked(&dir.join("manifest.json"), MANIFEST)?;
    let csv = checked(&dir.join("trials.csv"), TRIALS)?;
    let quick = Scope {
        manifest: MANIFEST,
        engine: "mujoco",
        step_ns: "1000000",
        case: "medium.quality",
    };
    let local = Scope {
        case: "medium.retained",
        ..quick
    };
    let quality = fit(&csv, quick);
    let retained = fit(&csv, local);

    // Only the two distributions are available when choosing. Evaluate each
    // joint bin once per question, without replaying the original trajectories.
    let predictions = BUDGETS.map(|(limit_ms, max_requests)| {
        let score = |ticks, requests: &u32| {
            if ticks <= limit_ms / TICK_MS && *requests <= max_requests {
                Grade::Pass
            } else {
                Grade::Fail
            }
        };
        let a = quality.estimate(&quick, score).unwrap();
        let b = retained.estimate(&local, score).unwrap();
        let choice = if a.passed > b.passed {
            Some("quality")
        } else if b.passed > 0 {
            Some("retained")
        } else {
            None
        };
        json!({
            "limit_ms":limit_ms, "max_requests":max_requests,
            "quality":counts(a), "retained":counts(b), "choice":choice,
        })
    });
    println!(
        "{}",
        json!({
            "batch":"a683ce89a2584aac80a6", "tick_ms":TICK_MS,
            "fit_roots":FIT.collect::<Vec<_>>(), "predictions":predictions,
        })
    );
    Ok(())
}
