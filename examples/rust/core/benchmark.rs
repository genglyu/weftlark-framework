//! Same signal, counts, four clock reads and checksum as weftlark-cpp/tools/benchmark.cpp.
#![forbid(unsafe_code)]
mod support;
use std::{cell::Cell, time::Instant};
use weftlark::*;
const WARM: u32 = 10_000;
const COUNT: u32 = 100_000;
struct Echo(Skill);
impl<const N: usize> LocalSkill<Inline<N>> for Echo {
    fn identity(&self) -> Skill {
        self.0
    }
    fn decide(&mut self, f: Frame<'_, Inline<N>>) -> Choice<Inline<N>> {
        let o = f.observation.unwrap();
        assert!(o.clear);
        Choice::Propose(Proposal {
            seq: f.last_seq + 1,
            sample: o.sample,
            expires_ns: f.now + 8,
            values: o.values,
        })
    }
}
struct Sink<'a>(&'a Cell<i64>);
impl<S: Storage> Platform<S> for Sink<'_> {
    fn try_write(&mut self, w: Write<S>) -> bool {
        self.0
            .set(self.0.get() + i64::from(*w.values.as_slice().last().unwrap()));
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {
        panic!("barrier in loop");
    }
}
fn run<const N: usize>() {
    let n = N;
    let (p, k, g, mut o) = support::fixture::<N>(2, 10, 1_000_000);
    let checksum = Cell::new(0);
    let mut r = Resource::bind(p, Sink(&checksum)).unwrap();
    let mut provider = Echo(p.skill);
    r.receive(0, Role::Issuer, k, &Event::Delegate(g)).unwrap();
    let mut times: [Vec<u64>; 4] = std::array::from_fn(|_| vec![0; COUNT as usize]);
    for i in 1..=WARM + COUNT {
        let now = u64::from(i) * 5;
        o.sample = i;
        o.stamp.sampled_ns = now;
        o.values.as_mut_slice()[n - 1] = (i % 2) as i32;
        let t0 = Instant::now();
        let observed = r.receive(now, Role::Observer, k, &Event::Observe(o));
        let t1 = Instant::now();
        let planned = r.step(now, k, &mut provider);
        let t2 = Instant::now();
        let sent = r.receive(now, Role::Writer, k, &Event::Commit(i));
        let t3 = Instant::now();
        assert!(observed.is_ok() && planned.is_ok() && matches!(sent, Ok(Some(_))));
        if i <= WARM {
            continue;
        }
        let j = (i - WARM - 1) as usize;
        for (idx, dt) in [t1 - t0, t2 - t1, t3 - t2, t3 - t0].into_iter().enumerate() {
            times[idx][j] = dt.as_nanos() as u64;
        }
    }
    assert_eq!(checksum.get(), i64::from((WARM + COUNT) / 2));
    for (label, mut v) in ["observe", "step", "commit", "loop"].into_iter().zip(times) {
        v.sort_unstable();
        let len = COUNT as usize;
        println!(
            "{n},{label},{COUNT},{},{},{},{},{}",
            v[len / 2 - 1],
            v[len * 95 / 100 - 1],
            v[len * 99 / 100 - 1],
            v[len * 999 / 1000 - 1],
            v[len - 1]
        );
    }
}
fn main() {
    println!("axes,stage,n,p50_ns,p95_ns,p99_ns,p999_ns,max_ns");
    run::<1>();
    run::<22>();
    run::<32>();
    run::<52>();
    run::<257>();
}
