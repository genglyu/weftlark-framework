//! Periodic host or guest timing probe. No hardware, scheduling changes or I/O
//! in the measured loop. The clock advances while the thread is descheduled.
#![forbid(unsafe_code)]
mod support;

use std::{
    cell::Cell,
    thread,
    time::{Duration, Instant},
};
use weftlark::*;

const AXES: usize = 22;
const PERIOD: u64 = 1_000_000;
const CYCLES: usize = 5000;

struct Mock<'a>(&'a Cell<usize>);
impl Platform<Inline<AXES>> for Mock<'_> {
    fn try_write(&mut self, w: Write<Inline<AXES>>) -> bool {
        std::hint::black_box(w);
        self.0.set(self.0.get() + 1);
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

struct Follow {
    identity: Skill,
    deadline: u64,
}
impl LocalSkill<Inline<AXES>> for Follow {
    fn identity(&self) -> Skill {
        self.identity
    }
    fn decide(&mut self, f: Frame<'_, Inline<AXES>>) -> Choice<Inline<AXES>> {
        let Some(o) = f.observation.filter(|o| o.clear) else {
            return Choice::None;
        };
        Choice::Propose(Proposal {
            seq: f.last_seq + 1,
            sample: o.sample,
            values: o.values,
            expires_ns: self.deadline,
        })
    }
}

#[derive(Clone, Copy, Default)]
struct Sample {
    wake: u64,
    done: u64,
    wrote: bool,
    skipped: bool,
}

fn report(label: &str, mut data: Vec<u64>) {
    if data.is_empty() {
        return;
    }
    data.sort_unstable();
    let q = |p: usize| data[(data.len() * p).div_ceil(1000) - 1];
    println!(
        "{label} n={} p50={} p99={} p999={} max={}",
        data.len(),
        q(500),
        q(990),
        q(999),
        q(1000)
    );
}

fn main() {
    let (profile, key, grant, mut obs) = support::fixture::<AXES>(PERIOD / 4, PERIOD, MAX_TIME);
    let count = Cell::new(0);
    let mut gate = Resource::bind(profile, Mock(&count)).unwrap();
    let mut skill = Follow {
        identity: profile.skill,
        deadline: 0,
    };
    let mut samples = vec![Sample::default(); CYCLES];
    // Touch the measurement buffer before the first release. No printing in the loop.
    for row in &mut samples {
        std::hint::black_box(row).wake = 1;
    }
    gate.receive(0, Role::Issuer, key, &Event::Delegate(grant))
        .unwrap();
    let clock = Instant::now();
    let now = || clock.elapsed().as_nanos() as u64;
    for (i, row) in samples.iter_mut().enumerate() {
        let release = (i as u64 + 1) * PERIOD;
        let end = release + PERIOD;
        loop {
            let t = now();
            if t >= release {
                row.wake = t - release;
                break;
            }
            thread::sleep(Duration::from_nanos(release - t));
        }
        // Preserve every missed release in the denominator. Never send catch-up commands.
        if row.wake >= PERIOD {
            gate.tick(now()).unwrap();
            row.skipped = true;
        } else {
            obs.sample = i as u32 + 1;
            obs.stamp.sampled_ns = now();
            obs.values.as_mut_slice()[AXES - 1] = (i % 2) as i32;
            gate.receive(now(), Role::Observer, key, &Event::Observe(obs))
                .unwrap();
            skill.deadline = end;
            let result = gate.step(now(), key, &mut skill).and_then(|()| {
                let seq = gate.pending().ok_or(Error::NoCandidate)?.seq;
                gate.receive(now(), Role::Writer, key, &Event::Commit(seq))
            });
            match result {
                Ok(Some(w)) => {
                    assert!(w.ends_ns < end);
                    row.wrote = true;
                }
                Err(Error::InvalidWindow | Error::NoCandidate | Error::StaleSample) => {}
                _ => panic!("unexpected result {result:?}"),
            }
        }
        row.done = now() - release;
    }
    let skipped = samples.iter().filter(|s| s.skipped).count();
    let written = samples.iter().filter(|s| s.wrote).count();
    assert_eq!(count.get(), written);
    let no_margin = CYCLES - written - skipped;
    let late = samples
        .iter()
        .filter(|s| s.wrote && s.done >= PERIOD)
        .count();
    let missed = samples.iter().filter(|s| s.done >= PERIOD).count();
    println!(
        "axes={AXES} period_ns={PERIOD} tick_ns={} releases={CYCLES} writes={written} skipped={skipped} withheld={no_margin} missed_deadlines={missed} late_returns={late}",
        profile.tick_ns
    );
    report("wake_ns", samples.iter().map(|s| s.wake).collect());
    report("completion_ns", samples.iter().map(|s| s.done).collect());
    report(
        "active_ns",
        samples
            .iter()
            .filter(|s| !s.skipped)
            .map(|s| s.done - s.wake)
            .collect(),
    );
    // Keep the exceptional releases inspectable without doing I/O during control.
    for (i, row) in samples.iter().enumerate() {
        if !row.wrote || row.done >= PERIOD {
            let disposition = if row.skipped {
                "skipped"
            } else if row.wrote {
                "late_return"
            } else {
                "withheld"
            };
            println!(
                "release={} disposition={disposition} wake_ns={} completion_ns={}",
                i + 1,
                row.wake,
                row.done
            );
        }
    }
}
