//! Offline docking experiment. Run all verifiers on each saved trajectory,
//! then compare each pair of releases. The verifier never drives the car.
#![forbid(unsafe_code)]
mod policies;
mod probe;
mod review;
mod sim;
mod station;

use sim::{Frame, Scene};
use std::io::{self, BufRead};
use weftlark::Grade::{self, *};
use weftlark_supervision::cross_review::{Decision, Outcome, Split, Trial, Version::*};

const ACTIONS: [fn(&[Frame]) -> i16; 3] = [policies::act0, policies::act1, policies::act2];
const CHECKS: [fn(&[Frame]) -> Grade; 3] = [policies::judge0, policies::judge1, policies::judge2];

struct Scored {
    truth: Grade,
    answers: [Grade; 3],
    effort: i32,
}

fn run(group: &str, split: Split, scenes: &[Scene], raw: bool) {
    let starts = review::roster(scenes.len());
    let plans = [(0, 1), (1, 2), (0, 2)]
        .map(|(i, j)| ([i, j], review::plan(group, split, &starts, [i, j])));
    let mut rows = Vec::with_capacity(scenes.len());
    let mut witnesses = [[0; 3]; 3];
    let mut observed = [0, 1, 2].map(|_| std::collections::HashMap::new());
    for (id, &scene) in scenes.iter().enumerate() {
        rows.push([0, 1, 2].map(|a| {
            let t = sim::run(scene, ACTIONS[a]);
            let answers = CHECKS.map(|judge| judge(&t.frames));
            if !raw {
                let bucket = observed[a].entry(t.frames.clone()).or_insert([0_usize; 2]);
                bucket[usize::from(t.success())] += 1;
                if split == Split::Holdout {
                    let (full, same) = sim::witnesses(scene, &t, group == "normal");
                    witnesses[a][0] += usize::from(full);
                    witnesses[a][1] += usize::from(same);
                    witnesses[a][2] += usize::from(full && answers[a] == Unknown);
                }
            }
            if raw {
                let commands = t.frames[1..=sim::DRIVE]
                    .iter()
                    .map(|frame| frame.command.to_string())
                    .collect::<Vec<_>>()
                    .join("|");
                println!(
                    "{group},{id},{a},{},{},{},{},{},{},{},{:?},{:?},{:?},{commands}",
                    u8::from(t.success()),
                    t.max_x,
                    t.max_v,
                    t.effort,
                    t.last_drive,
                    t.final_x,
                    t.final_v,
                    answers[0],
                    answers[1],
                    answers[2]
                );
            }
            Scored {
                truth: if t.success() { Pass } else { Fail },
                answers,
                effort: t.effort,
            }
        }));
    }
    if raw {
        return;
    }
    for (a, histories) in observed.iter().enumerate() {
        let mut ambiguous = 0;
        let mut records = 0;
        for &[lost, won] in histories.values() {
            if lost > 0 && won > 0 {
                ambiguous += 1;
                records += lost + won;
            }
        }
        println!("{group} action={a} mixed_histories={ambiguous} affected_starts={records}");
        if split == Split::Holdout {
            let [full, same, unknown] = witnesses[a];
            println!(
                "position/bias alternatives: full={full} same_stratum={same} full_and_unknown={unknown}"
            );
        }
    }
    for (versions, plan) in plans {
        let pairs = rows.iter().zip(&starts).map(|(row, &start)| {
            [0, 1].map(|side| {
                let trace = review::trace(&plan, start, side);
                // In memory each answer was computed from this exact run. When
                // importing records, read and check their original trace keys.
                let score = &row[versions[side]];
                Trial {
                    trace,
                    truth: score.truth,
                    decisions: [0, 1].map(|j| Decision {
                        trace,
                        verifier: plan.verifiers[j],
                        verdict: score.answers[versions[j]],
                    }),
                }
            })
        });
        let r = plan
            .compare(pairs)
            .expect("paired, complete in-memory trials");
        let [old, new] = versions;
        println!(
            "{group}  {old}->{new}  starts={}  recovered={}  regressed={}",
            r.starts(),
            r.actual(Fail, Pass),
            r.actual(Pass, Fail)
        );
        println!(
            "action verifier success confirmed false_pass false_fail unknown_ok unknown_bad effort"
        );
        for (i, action) in [Baseline, Candidate].into_iter().enumerate() {
            let a = versions[i];
            let effort: i64 = rows.iter().map(|row| i64::from(row[a].effort)).sum();
            for (j, verifier) in [Baseline, Candidate].into_iter().enumerate() {
                let count = |truth, decision| r.count(action, verifier, truth, decision);
                let ok = count(Pass, Pass) + count(Pass, Fail) + count(Pass, Unknown);
                println!(
                    "{a} {} {ok} {} {} {} {} {} {effort}",
                    versions[j],
                    count(Pass, Pass),
                    count(Fail, Pass),
                    count(Pass, Fail),
                    count(Pass, Unknown),
                    count(Fail, Unknown)
                );
            }
        }
        let confirmed = Outcome {
            truth: Pass,
            verdict: Pass,
        };
        println!(
            "confirmed on both={}  old false passes on old traces now rejected={} now unknown={}  new false passes on old traces={}",
            r.transitions(confirmed, confirmed),
            r.decisions(Baseline, Fail, Pass, Fail),
            r.decisions(Baseline, Fail, Pass, Unknown),
            r.decisions(Baseline, Fail, Fail, Pass) + r.decisions(Baseline, Fail, Unknown, Pass)
        );
    }
}

/// Recompute the archived strata from full frame comparisons, independently
/// of the summary counters and without counting alternatives as extra starts.
fn witness_table() {
    let held = sim::benchmark(true);
    let labels = ["ok_pass", "bad_pass", "ok_fail", "unknown", "bad_fail"];
    println!("group,actor,outcome,n,full,same,only_full");
    for (group, scenes) in ["normal", "stress", "shift"]
        .into_iter()
        .zip(held.chunks(1024))
    {
        for (a, act) in ACTIONS.into_iter().enumerate() {
            let mut counts = [[0_usize; 3]; 5];
            for &scene in scenes {
                let t = sim::run(scene, act);
                let kind = match (t.success(), CHECKS[a](&t.frames)) {
                    (true, Pass) => 0,
                    (false, Pass) => 1,
                    (true, Fail) => 2,
                    (_, Unknown) => 3,
                    (false, Fail) => 4,
                };
                let (full, same) = sim::witnesses(scene, &t, group == "normal");
                counts[kind][0] += 1;
                counts[kind][1] += usize::from(full);
                counts[kind][2] += usize::from(same);
            }
            for (label, [n, full, same]) in labels.into_iter().zip(counts) {
                println!("{group},{a},{label},{n},{full},{same},{}", full - same);
            }
        }
    }
}

#[test]
fn opposite_outcomes_within_the_normal_stratum() {
    let scene = sim::benchmark(true)[91];
    assert_eq!((scene[0], scene[4]), (-73, -2));
    let mut other = scene;
    other[0] -= 1;
    other[4] += 1;
    let [miss, hit] = [scene, other].map(|s| sim::run(s, policies::act2));
    assert!(!miss.success() && hit.success());
    assert_eq!(miss.frames, hit.frames);
    assert_eq!(policies::judge2(&miss.frames), Unknown);
    assert_eq!(sim::witnesses(scene, &miss, true), (true, true));
}

/// Post-study sensitivity only. Keep the original controller and visible
/// trajectory. No information from the referee goes to either verifier.
fn calibration() {
    let held = sim::benchmark(true);
    let mut counts = [[0_usize; 5]; 2];
    for &scene in &held[..1024] {
        let t = sim::run(scene, policies::act2);
        let evidence = sim::witnesses(scene, &t, true);
        for (cells, bound) in counts.iter_mut().zip([6, 2]) {
            let answer = policies::with_bias_bound(&t.frames, bound);
            cells[0] += usize::from(answer == Pass && t.success());
            cells[1] += usize::from(answer == Pass && !t.success());
            cells[2] += usize::from(answer == Fail && t.success());
            cells[3] += usize::from(answer == Unknown);
            cells[4] += usize::from(answer == Pass && t.success() && evidence.0);
        }
    }
    println!("post-hoc: normal starts=1024 fixed action=2");
    println!(
        "bias_bound confirmed false_pass false_fail unknown confirmed_with_full_domain_counterexample"
    );
    for (bound, [ok, fp, fr, unknown, conflict]) in [6, 2].into_iter().zip(counts) {
        println!("{bound} {ok} {fp} {fr} {unknown} {conflict}");
    }
}

fn challenge() -> io::Result<Vec<Scene>> {
    let scenes = io::stdin()
        .lock()
        .lines()
        .map(|line| line.map(|s| sim::parse(&s)))
        .collect::<io::Result<Vec<_>>>()?;
    if scenes.len() != 1024
        || scenes
            .iter()
            .collect::<std::collections::HashSet<_>>()
            .len()
            != 1024
    {
        return Err(io::Error::other("expected 1024 distinct challenge inputs"));
    }
    Ok(scenes)
}

fn main() -> io::Result<()> {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let mode = args.first().map_or("--demo", String::as_str);
    if mode == "--station" {
        return station::run(&args[1..]);
    }
    if mode == "--probe" {
        return probe::run(&args[1..]);
    }
    if mode == "--check-window" && args.len() == 1 {
        return review::check_window();
    }
    if mode == "--check-observation" && args.len() == 1 {
        return review::check(review::observation);
    }
    let raw = args.get(1).is_some_and(|s| s == "--cases");
    if args.len() > 1
        && (args.len() != 2 || !raw || matches!(mode, "--check" | "--calibration" | "--witnesses"))
    {
        return Err(io::Error::other("expected one mode and optional --cases"));
    }
    if raw {
        println!(
            "group,id,actor,truth,max_x,max_v,effort,last_drive,final_x,final_v,j0,j1,j2,commands"
        );
    }
    match mode {
        "--check" => return review::check(review::projection),
        "--calibration" => calibration(),
        "--witnesses" => witness_table(),
        "--demo" => {
            let a = [-90, 50, 100, 50, 0, 100, 1, 30, 2, 42, 0, 222];
            let mut b = a;
            b[10] = 1;
            run("twins", Split::Practice, &[a, b], raw);
        }
        "--practice" => {
            let dev = sim::benchmark(false);
            run("dev_normal", Split::Practice, &dev[..256], raw);
            run("dev_stress", Split::Practice, &dev[256..], raw);
        }
        "--holdout" => {
            let held = sim::benchmark(true);
            assert_eq!(held.len(), 3072);
            for (name, group) in ["normal", "stress", "shift"]
                .into_iter()
                .zip(held.chunks(1024))
            {
                run(name, Split::Holdout, group, raw);
            }
        }
        "--round1" | "--round2" => {
            let scenes = challenge()?;
            run(&mode[2..], Split::Challenge, &scenes, raw);
        }
        _ => {
            return Err(io::Error::other(
                "expected --demo, --practice, --round1, --round2, --holdout, --calibration, --witnesses, --station, --probe, --check-window, --check-observation or --check",
            ));
        }
    }
    Ok(())
}
