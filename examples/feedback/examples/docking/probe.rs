//! Frozen active approach and separate conditional sensing controls.
//! Only the simulated host sees the scene. Both arms retain ticks 39..=42.
mod twins;

use super::{
    challenge,
    policies::{self, probe},
    review,
    sim::{self, Scene},
};
use std::io;
use weftlark::Grade::{self, *};
use weftlark_supervision::cross_review::{Decision, Outcome, Split, Trial, Version::*};

const MODES: [&str; 10] = [
    "none",
    "shared",
    "independent",
    "pre",
    "first",
    "conflict",
    "minus2",
    "plus2",
    "minus6",
    "plus6",
];

// A separate observation of an *existing* visible reference with the camera's
// own bias. Generate only at available sample times, including camera delay.
// The scalar archive cannot supply these readings.
fn references(scene: Scene, t: &sim::Trial) -> [Vec<i16>; 10] {
    let seed = scene[11] as u64;
    let observe = |seed, n| {
        let mut rng = sim::Rng(seed);
        (0..n)
            .map(|_| (scene[4] + rng.integer(-1, 1)) as i16)
            .collect::<Vec<_>>()
    };
    let visible = |seed| {
        let all = observe(seed, sim::END + 1);
        t.frames
            .iter()
            .filter_map(|f| f.camera.map(|(i, _)| all[i]))
            .collect::<Vec<_>>()
    };
    let shared = visible(seed);
    let independent = visible(seed ^ 0xd0bb_74b0_68ca_96fa);
    let pre = observe(seed ^ 0x1d90_d606_f2a7_a940, 16);
    let first = vec![independent[0]];
    let mut conflict = independent.clone();
    *conflict.last_mut().unwrap() += 6;
    let [m2, p2, m6, p6] = [-2, 2, -6, 6].map(|d| independent.iter().map(|v| v + d).collect());
    [
        vec![],
        shared,
        independent,
        pre,
        first,
        conflict,
        m2,
        p2,
        m6,
        p6,
    ]
}

fn delays(mode: usize) -> &'static [usize] {
    if mode < 4 {
        &[0, 1, 2, 3, 4, 5, 6]
    } else {
        &[0, 6]
    }
}

#[derive(Default, Copy, Clone)]
struct Counts {
    confirmed: usize,
    rejected: usize,
    false_pass: usize,
    false_fail: usize,
    conflict: usize,
    lost: usize,
    resolved: usize,
}

// The baseline trajectory is the only input to this arm. A delayed read
// can explain a past outcome. It cannot become an earlier decision.
fn extended(batch: &str, groups: &[&str], scenes: &[Scene], raw: bool) {
    let mut totals = [[Counts::default(); 7]; MODES.len()];
    if raw {
        println!("group,id,mode,delay,zero_count,truth,j2,jstrict,verdict");
    }
    let size = scenes.len() / groups.len();
    for (index, &scene) in scenes.iter().enumerate() {
        let (group, id) = (groups[index / size], index % size);
        let t = sim::run(scene, policies::act2);
        let truth = if t.success() { Pass } else { Fail };
        let old = policies::judge2(&t.frames);
        let strict = probe::judge(&t.frames, &[], &[]).unwrap_or(Unknown);
        let coast = t.coast(scene);
        for (i, zero) in references(scene, &t).iter().enumerate() {
            let mode = MODES[i];
            for &delay in delays(i) {
                let c = &mut totals[i][delay];
                let answer = probe::judge(&t.frames, zero, &coast[..delay]);
                c.conflict += usize::from(answer.is_err());
                let grade = answer.unwrap_or(Unknown);
                c.confirmed += usize::from(grade == Pass && truth == Pass);
                c.rejected += usize::from(grade == Fail && truth == Fail);
                c.false_pass += usize::from(grade == Pass && truth == Fail);
                c.false_fail += usize::from(grade == Fail && truth == Pass);
                c.lost += usize::from(old == truth && grade != truth);
                c.resolved += usize::from(old == Unknown && grade == truth);
                if raw {
                    println!(
                        "{group},{id},{mode},{delay},{},{},{old:?},{strict:?},{grade:?}",
                        zero.len(),
                        u8::from(t.success())
                    );
                }
            }
        }
    }
    if raw {
        return;
    }
    println!(
        "batch,mode,extra_ticks,n,confirmed,rejected,false_pass,false_fail,unknown,conflict,lost_correct,resolved"
    );
    let n = scenes.len();
    for (i, mode) in MODES.iter().enumerate() {
        for &delay in delays(i) {
            let c = totals[i][delay];
            let unknown = n - c.confirmed - c.rejected - c.false_pass - c.false_fail;
            println!(
                "{batch},{mode},{delay},{n},{},{},{},{},{unknown},{},{},{}",
                c.confirmed, c.rejected, c.false_pass, c.false_fail, c.conflict, c.lost, c.resolved
            );
        }
    }
}

fn cases(group: &str, id: usize, actor: usize, t: &sim::Trial, old: Grade, new: Grade) {
    let commands = t.frames[1..=sim::DRIVE]
        .iter()
        .map(|f| f.command.to_string())
        .collect::<Vec<_>>()
        .join("|");
    println!(
        "{group},{id},{actor},{},{},{},{},{},{},{},{old:?},{new:?},{commands}",
        u8::from(t.success()),
        t.max_x,
        t.max_v,
        t.effort,
        t.last_drive,
        t.final_x,
        t.final_v
    );
}

// Keep a separate plan per stratum. Re-read both executions without changing
// a single observed frame. Preserve the joint result of the two cross-reads.
fn strict(group: &str, split: Split, scenes: &[Scene], raw: bool) {
    let starts = review::roster(scenes.len());
    let plan = review::plan(group, split, &starts, [2, 3]);
    let mut cost = [0; 2];
    let rows = scenes.iter().enumerate().map(|(i, &scene)| {
        [0, 1].map(|side| {
            let trace = review::trace(&plan, starts[i], side);
            let act = [policies::act2, probe::act][side];
            let t = sim::run(scene, act);
            cost[side] += t.effort;
            let old = policies::judge2(&t.frames);
            let new = probe::judge(&t.frames, &[], &[]).unwrap_or(Unknown);
            if raw {
                cases(group, i, side + 2, &t, old, new);
            }
            Trial {
                trace,
                truth: if t.success() { Pass } else { Fail },
                decisions: [0, 1].map(|j| Decision {
                    trace,
                    verifier: plan.verifiers[j],
                    verdict: [old, new][j],
                }),
            }
        })
    });
    let r = plan.compare(rows).expect("complete paired runs");
    if raw {
        return;
    }
    let ok = Outcome {
        truth: Pass,
        verdict: Pass,
    };
    let unknown = |v| r.count(v, v, Pass, Unknown) + r.count(v, v, Fail, Unknown);
    println!(
        "{group} n={} recovered={} regressed={} confirmed={} lost_confirmed={} false_pass={} false_fail={} unknown={}→{} effort={}→{}",
        r.starts(),
        r.actual(Fail, Pass),
        r.actual(Pass, Fail),
        r.count(Candidate, Candidate, Pass, Pass),
        r.count(Baseline, Baseline, Pass, Pass) - r.transitions(ok, ok),
        r.count(Candidate, Candidate, Fail, Pass),
        r.count(Candidate, Candidate, Pass, Fail),
        unknown(Baseline),
        unknown(Candidate),
        cost[0],
        cost[1]
    );
    for t in [Pass, Fail] {
        let original = Outcome {
            truth: t,
            verdict: Unknown,
        };
        let kept = Outcome {
            truth: t,
            verdict: t,
        };
        println!(
            "  {t:?} old_unknown={} regraded={} same_truth_resolved={} verifier_only={} action_only={} either={} jointly_required={}",
            r.count(Baseline, Baseline, t, Unknown),
            r.decisions(Baseline, t, Unknown, t),
            r.transitions(original, kept),
            r.resolved(t, t, Unknown),
            r.resolved(t, Unknown, t),
            r.resolved(t, t, t),
            r.resolved(t, Unknown, Unknown)
        );
    }
}

/// Post-study control without a reference. Late deliveries and new encoder
/// readings have separate costs, even when they arrive at the same time.
fn queue(groups: &[&str], scenes: &[Scene]) {
    println!("group,id,delay,arrivals,truth,j2,jstrict,queued,coast,both");
    let size = scenes.len() / groups.len();
    for (index, &scene) in scenes.iter().enumerate() {
        let (group, id) = (groups[index / size], index % size);
        let t = sim::run(scene, policies::act2);
        let encoders = t.coast(scene);
        let old = policies::judge2(&t.frames);
        let strict = probe::judge(&t.frames, &[], &[]).unwrap_or(Unknown);
        for delay in 0..=encoders.len() {
            let arrived = &t.in_flight[..delay.min(t.in_flight.len())];
            let n = arrived.iter().flatten().count();
            let samples = &encoders[..delay];
            let recheck =
                |coast, extra| probe::review(&t.frames, &[], coast, extra).unwrap_or(Unknown);
            println!(
                "{group},{id},{delay},{n},{},{old:?},{strict:?},{:?},{:?},{:?}",
                u8::from(t.success()),
                recheck(&[], arrived),
                recheck(samples, &[]),
                recheck(samples, arrived)
            );
        }
    }
}

pub fn run(args: &[String]) -> io::Result<()> {
    let usage = || {
        io::Error::other(
            "--probe [practice|round1|round2|holdout|fresh|native|focused] [--cases|--conditions|--extended|--queue] or --probe holdout --twins",
        )
    };
    let batch = args.first().map_or("holdout", String::as_str);
    let mode = args.get(1).map_or("", String::as_str);
    if batch == "holdout" && mode == "--twins" && args.len() == 2 {
        return twins::check();
    }
    let extra = matches!(mode, "--conditions" | "--extended" | "--queue");
    if args.len() > 2
        || (!extra && !matches!(mode, "" | "--cases"))
        || (extra && batch == "focused")
    {
        return Err(usage());
    }
    let (groups, scenes, split): (&[&str], _, _) = match batch {
        "practice" => (
            &["dev_normal", "dev_stress"],
            sim::benchmark(false),
            Split::Practice,
        ),
        "round1" => (&["round1"], challenge()?, Split::Challenge),
        "round2" => (&["round2"], challenge()?, Split::Challenge),
        "holdout" => (
            &["normal", "stress", "shift"],
            sim::benchmark(true),
            Split::Holdout,
        ),
        "fresh" => (
            &["fresh_normal", "fresh_stress", "fresh_shift"],
            sim::fresh(),
            Split::Holdout,
        ),
        "native" => (
            &["native_normal", "native_stress", "native_shift"],
            sim::native(),
            Split::Holdout,
        ),
        "focused" => (&["focused"], sim::focused(), Split::Challenge),
        _ => return Err(usage()),
    };
    if mode == "--queue" {
        queue(groups, &scenes);
    } else if extra {
        extended(batch, groups, &scenes, mode == "--extended");
    } else {
        let raw = mode == "--cases";
        if raw {
            println!(
                "group,id,actor,truth,max_x,max_v,effort,last_drive,final_x,final_v,j2,jnew,commands"
            );
        }
        let size = scenes.len() / groups.len();
        for (group, rows) in groups.iter().zip(scenes.chunks_exact(size)) {
            strict(group, split, rows, raw);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn late_delivery_keeps_its_exposure_time_and_original_blackout() {
        let mut scene = sim::benchmark(true)[91];
        scene[6] = 3;
        scene[7] = 42;
        scene[8] = 2;
        let t = sim::run(scene, policies::act2);
        assert_eq!(
            t.in_flight.map(|s| s.map(|(i, _)| i)),
            [None, Some(41), Some(42)]
        );
        assert!(probe::review(&t.frames, &[], &[], &t.in_flight).is_ok());
        assert!(probe::review(&t.frames, &[], &[], &t.in_flight[1..]).is_err());
        assert!(probe::review(&t.frames, &[], &[], &[Some((43, 0))]).is_err());
    }

    #[test]
    fn queued_camera_alone_resolves_a_failure() {
        let s = sim::benchmark(true)[1024 + 837];
        let t = sim::run(s, policies::act2);
        assert!(!t.success());
        assert_eq!(probe::judge(&t.frames, &[], &t.coast(s)), Ok(Unknown));
        assert_eq!(
            probe::review(&t.frames, &[], &[], &t.in_flight[..1]),
            Ok(Unknown)
        );
        assert_eq!(
            probe::review(&t.frames, &[], &[], &t.in_flight[..2]),
            Ok(Fail)
        );
    }

    #[test]
    fn only_joint_observations_resolve_a_success() {
        let s = sim::benchmark(true)[1024 + 812];
        let t = sim::run(s, policies::act2);
        let coast = t.coast(s);
        assert!(t.success());
        assert_eq!(probe::judge(&t.frames, &[], &coast), Ok(Unknown));
        assert_eq!(
            probe::review(&t.frames, &[], &[], &t.in_flight),
            Ok(Unknown)
        );
        assert_eq!(
            probe::review(&t.frames, &[], &coast[..2], &t.in_flight[..2]),
            Ok(Unknown)
        );
        assert_eq!(
            probe::review(&t.frames, &[], &coast[..3], &t.in_flight),
            Ok(Pass)
        );
    }

    #[test]
    fn closer_but_too_fast_on_entry() {
        let s = sim::focused()[22];
        assert_eq!(s, [-149, 50, 100, 84, 3, 98, 0, 26, 0, 32, -6, 473559]);
        let old = sim::run(s, policies::act2);
        let new = sim::run(s, probe::act);
        assert!(old.success() && !new.success());
        assert!(new.max_x < old.max_x && new.final_v.abs() <= 0.5 && new.max_v > 0.5);
        assert_eq!(probe::judge(&new.frames, &[], &[]), Ok(Fail));
    }

    #[test]
    fn added_information_is_conditional() {
        let s = sim::benchmark(true)[91];
        let t = sim::run(s, policies::act2);
        assert_eq!(probe::judge(&t.frames, &[], &[]), Ok(Unknown));
        assert!(probe::judge(&t.frames, &[-3, 3], &[]).is_err());
        assert!(probe::judge(&t.frames, &[], &[0; 7]).is_err());
        assert!(probe::judge(&t.frames[..sim::END], &[], &[]).is_err());
    }
}
