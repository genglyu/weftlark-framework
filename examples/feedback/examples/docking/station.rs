//! Paired passive sensing study. One v2 trajectory per start. The simulator
//! alone owns unrounded states. The verifier sees only frames and counts.
mod sensor;

use super::{challenge, policies, review::id, sim};
use sensor::{MODES, Mode};
use std::io;
use weftlark::Grade::{self, *};
use weftlark_supervision::evidence_window::{Binding, Report, Slot, Window};

const PERIOD: u64 = 50_000_000;
const END: u64 = 42 * PERIOD;

fn acquisition(run: &str, mode: Mode, readings: [Option<i16>; 5]) -> ([Option<i16>; 5], usize) {
    // One simulator, with trusted ordering and zero transport delay. The
    // mode labels a simulated exposure schedule, never a policy input.
    let binding = Binding {
        plan: id(mode.label()),
        run: id(run),
        source: id("station.1"),
        calibration: id("zero.1"),
        clock: id("sim.1"),
    };
    let slots: [_; 5] = std::array::from_fn(|i| {
        let at = (38 + i as u64) * PERIOD;
        Slot {
            from_ns: at,
            through_ns: at,
            phase: id("after-motion"),
        }
    });
    let plan = Window {
        binding,
        slots: &slots,
        deadline_ns: END,
    };
    let reports: [_; 5] = std::array::from_fn(|i| {
        let tick = 38 + i as u64;
        let stamp = tick * PERIOD;
        match readings[i] {
            None if i < 5 - mode.attempts() => Report::Skip,
            None => Report::Miss,
            Some(value) => Report::Sample {
                binding: &binding,
                seq: tick,
                phase: id("after-motion"),
                low_ns: stamp,
                high_ns: stamp,
                ready_ns: stamp,
                value,
            },
        }
    });
    // This harness aborts on malformed data. A live verifier must withhold
    // the join, preserve earlier evidence and follow the approved fallback.
    let checked = plan
        .review(Some(binding), END, &reports)
        .expect("simulated schedule");
    let mut values = checked.values();
    (
        std::array::from_fn(|_| values.next().unwrap().copied()),
        checked.attempts,
    )
}

#[derive(Clone, Copy, Default)]
struct Counts {
    attempts: usize,
    valid: usize,
    confirmed: usize,
    false_pass: usize,
    false_fail: usize,
    resolved_ok: usize,
    resolved_bad: usize,
    lost: usize,
    unknown: usize,
    conflicts: usize,
}

impl Counts {
    fn record(&mut self, truth: bool, old: Grade, new: Grade) {
        self.confirmed += usize::from(truth && new == Pass);
        self.false_pass += usize::from(!truth && new == Pass);
        self.false_fail += usize::from(truth && new == Fail);
        self.resolved_ok += usize::from(old == Unknown && truth && new == Pass);
        self.resolved_bad += usize::from(old == Unknown && !truth && new == Fail);
        let correct = if truth { Pass } else { Fail };
        self.lost += usize::from(old == correct && new != old);
        self.unknown += usize::from(new == Unknown);
    }
}

/// Post-study finite error sweep. Every schedule evaluates the same five
/// slots, so absent readings can produce duplicate verifier inputs.
fn sweep(t: &sim::Trial) -> [usize; 3] {
    let mut counts = [0; 3];
    for index in 0..3_usize.pow(5) {
        // Base three, with the last tick varying fastest.
        let errors = [81, 27, 9, 3, 1].map(|step| ((index / step) % 3) as i16 - 1);
        let values = Mode::Random.sample(t.station_positions, errors);
        let result = policies::station::judge(&t.frames, values).unwrap_or(Unknown);
        counts[match result {
            Pass => 0,
            Fail => 1,
            Unknown => 2,
        }] += 1;
    }
    counts
}

/// Batches are contiguous slices of a single frozen sensor noise stream.
/// A missing reading consumes the same draw. Faults never resample a case.
pub fn run(args: &[String]) -> io::Result<()> {
    let usage = || {
        io::Error::other(
            "--station [practice|round1|round2|holdout|fresh] [--cases|--recheck|--sweep]",
        )
    };
    let batch = args.first().map_or("holdout", String::as_str);
    let (groups, scenes, offset): (&[&str], _, _) = match batch {
        "practice" => (&["dev_normal", "dev_stress"], sim::benchmark(false), 0),
        "round1" => (&["round1"], challenge()?, 512),
        "round2" => (&["round2"], challenge()?, 1536),
        "holdout" => (&["normal", "stress", "shift"], sim::benchmark(true), 2560),
        "fresh" => (
            &["fresh_normal", "fresh_stress", "fresh_shift"],
            sim::fresh(),
            5632,
        ),
        _ => return Err(usage()),
    };
    let format = args.get(1).map_or("", String::as_str);
    if args.len() > 2 {
        return Err(usage());
    }
    match format {
        "--cases" => println!("group,id,mode,attempts,s38,s39,s40,s41,s42,truth,old,new"),
        "--sweep" => println!("group,id,truth,old,pass,fail,unknown"),
        "--recheck" => println!("group,id,truth,old,new"),
        "" => println!(
            "batch,mode,n,attempts,valid,confirmed,false_pass,false_fail,resolved_success,resolved_failure,lost_correct,unknown,conflicts"
        ),
        _ => return Err(usage()),
    }
    let mut rng = sim::Rng(sensor::SEED);
    for _ in 0..offset {
        sensor::errors(&mut rng);
    }
    let mut totals = [Counts::default(); MODES.len()];
    let n = scenes.len();
    let size = n / groups.len();
    for (start, scene) in scenes.into_iter().enumerate() {
        let group = groups[start / size];
        let i = start % size;
        let run = format!("{group}.{i}");
        let t = sim::run(scene, policies::act2);
        let old = policies::judge2(&t.frames);
        let truth = u8::from(t.success());
        if format == "--sweep" {
            let [pass, fail, unknown] = sweep(&t);
            println!("{group},{i},{truth},{old:?},{pass},{fail},{unknown}");
            continue;
        }
        if format == "--recheck" {
            let new = policies::station::recheck(&t.frames).unwrap_or(Unknown);
            println!("{group},{i},{truth},{old:?},{new:?}");
            continue;
        }
        let errors = sensor::errors(&mut rng);
        for (mode, counts) in MODES.into_iter().zip(&mut totals) {
            let samples = mode.sample(t.station_positions, errors);
            let (values, attempts) = acquisition(&run, mode, samples);
            let decision = policies::station::judge(&t.frames, values);
            let new = decision.unwrap_or(Unknown);
            counts.conflicts += usize::from(decision.is_err());
            counts.attempts += attempts;
            counts.valid += values.iter().flatten().count();
            counts.record(t.success(), old, new);
            if format == "--cases" {
                let fields = values
                    .map(|v| v.map(|x| x.to_string()).unwrap_or_default())
                    .join(",");
                println!(
                    "{group},{i},{},{attempts},{fields},{truth},{old:?},{new:?}",
                    mode.label()
                );
            }
        }
    }
    if format.is_empty() {
        for (mode, c) in MODES.into_iter().zip(totals) {
            println!(
                "{batch},{},{n},{},{},{},{},{},{},{},{},{},{}",
                mode.label(),
                c.attempts,
                c.valid,
                c.confirmed,
                c.false_pass,
                c.false_fail,
                c.resolved_ok,
                c.resolved_bad,
                c.lost,
                c.unknown,
                c.conflicts
            );
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn testing_only_constant_offsets_misses_ambiguous_histories() {
        let trial = sim::run(sim::fresh()[2048 + 724], policies::act2);
        let check = |errors| {
            let values = Mode::Random.sample(trial.station_positions, errors);
            policies::station::judge(&trial.frames, values)
        };
        assert!(trial.success());
        assert_eq!(check([-1; 5]), Ok(Pass));
        assert_eq!(check([1; 5]), Ok(Pass));
        assert_eq!(check([-1, -1, -1, 1, 1]), Ok(Unknown));
        assert_eq!(sweep(&trial), [237, 0, 6]);
    }

    // Independently found alternatives for every unresolved start in the two
    // three-stratum cohorts. Only drag and allowed station error may differ.
    #[test]
    fn identical_measurements_can_still_have_opposite_truth() {
        let original = sim::benchmark(true);
        let fresh = sim::fresh();
        let mut rng = sim::Rng(sensor::SEED);
        for _ in 0..2560 {
            sensor::errors(&mut rng);
        }
        let draws: Vec<_> = (0..6144).map(|_| sensor::errors(&mut rng)).collect();
        for (index, drag, alternate_errors) in [
            (1024 + 43, 84, [-1, 0, 0, 0, -1]),
            (1024 + 211, 63, [1, 1, 0, -1, 1]),
            (2048 + 660, 91, [0, 1, 0, 0, 1]),
            (3072 + 366, 62, [-1, -1, 0, -1, -1]),
            (3072 + 682, 62, [-1, 1, 1, 0, -1]),
            (4096 + 130, 77, [1, 0, -1, 0, 1]),
            (4096 + 347, 93, [-1, 1, -1, 1, -1]),
            (4096 + 351, 81, [-1, 0, -1, -1, -1]),
            (4096 + 672, 80, [1, 0, 0, 0, 0]),
        ] {
            let scene = if index < 3072 {
                original[index]
            } else {
                fresh[index - 3072]
            };
            let mut changed = scene;
            changed[3] = drag;
            let [a, b] = [scene, changed].map(|input| sim::run(input, policies::act2));
            assert_eq!(a.frames, b.frames);
            let values = Mode::Random.sample(a.station_positions, draws[index]);
            assert_eq!(
                values,
                Mode::Random.sample(b.station_positions, alternate_errors)
            );
            assert_ne!(a.success(), b.success());
            assert_eq!(policies::station::judge(&a.frames, values), Ok(Unknown));
        }
    }
}
