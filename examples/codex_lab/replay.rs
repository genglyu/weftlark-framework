//! Allocation-free decision and write replay for the two-slide fixture.
//! The input observations are trusted test data. No authority is imported.
#[path = "memory.rs"]
pub mod memory;
use memory::{Layout, PERIOD, Player, STEPS, Table};
use weftlark::*;

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}

#[derive(Default)]
pub struct Simulation {
    writes: [[i32; 2]; STEPS],
    count: usize,
    pub request: Option<Id>,
}

impl Simulation {
    pub fn writes(&self) -> &[[i32; 2]] {
        &self.writes[..self.count]
    }
}

impl Platform<Layout> for Simulation {
    fn try_write(&mut self, w: Write<Layout>) -> bool {
        assert_eq!(w.seq as usize, self.count + 1);
        assert_eq!(w.starts_ns, self.count as u64 * PERIOD);
        assert_eq!(w.ends_ns, w.starts_ns + PERIOD);
        self.writes[self.count] = w.values.as_slice().try_into().unwrap();
        self.count += 1;
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

pub fn play(table: Table, goal: [i32; 2], samples: &[Option<[i32; 2]>]) -> Option<Simulation> {
    let mut skill = Player::new(table, goal)?;
    if samples.is_empty() || samples.len() > STEPS {
        return None;
    }
    let key = Key {
        resource: id("slides"),
        task: id("move"),
        generation: 1,
    };
    let profile = Profile::<Layout> {
        resource: key.resource,
        profile: id("joint.v1"),
        clock: id("episode"),
        frame: id("bench"),
        context: id("fixture"),
        epoch: 1,
        floor: 0,
        skill: skill.identity(),
        tick_ns: PERIOD,
        ttl_ns: 3 * PERIOD,
        axes: Axes::from_slice(&["R_servo0", "R_servo1"].map(|n| Axis {
            name: id(n),
            unit: id("um"),
            min: -18_000,
            max: 18_000,
            max_step: 18_000,
            initial: 0,
        }))
        .unwrap(),
        inputs: Axes::from_slice(&["R_slide0", "R_slide1"].map(|n| Signal {
            name: id(n),
            unit: id("um"),
        }))
        .unwrap(),
    };
    let grant = Grant {
        profile: profile.profile,
        epoch: 1,
        context: profile.context,
        skill: skill.identity(),
        goal: id("settle"),
        deadline_ns: (STEPS as u64 + 3) * PERIOD,
        lower: Axes::from_slice(&[-18_000; 2]).unwrap(),
        upper: Axes::from_slice(&[18_000; 2]).unwrap(),
    };
    let mut sink = Simulation::default();
    let mut gate = Resource::bind(profile, &mut sink).ok()?;
    gate.receive(0, Role::Issuer, key, &Event::Delegate(grant))
        .ok()?;
    let mut reason = None;
    for (i, reading) in samples.iter().enumerate() {
        let now = i as u64 * PERIOD;
        let seq = i as u32 + 1;
        if let Some(values) = reading {
            let observation = Observe {
                sample: seq,
                clear: true,
                stamp: Stamp {
                    clock: profile.clock,
                    context: profile.context,
                    sampled_ns: now,
                    error_ns: 0,
                },
                values: Axes::from_slice(values).unwrap(),
            };
            let event = Event::Observe(observation);
            gate.receive(now, event.role(), key, &event).ok()?;
        }
        gate.step(now, key, &mut skill).ok()?;
        if let Some(help) = gate.help() {
            if i + 1 != samples.len() {
                return None;
            }
            reason = Some(help.request.reason);
            break;
        }
        let pending = gate.pending()?;
        if pending.seq != seq || pending.sample != seq || pending.expires_ns != now + 2 * PERIOD {
            return None;
        }
        let commit = Event::Commit(seq);
        gate.receive(now, commit.role(), key, &commit).ok()??;
        gate.receive(now, Role::Device, key, &Event::Ack(seq))
            .ok()?;
    }
    if reason.is_none() && samples.len() != STEPS {
        return None;
    }
    let end = (samples.len() - usize::from(reason.is_some())) as u64 * PERIOD;
    let finish = Event::Finish;
    gate.receive(end, finish.role(), key, &finish).ok()?;
    sink.request = reason;
    Some(sink)
}
