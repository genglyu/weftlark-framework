use crate::api::*;
use std::collections::BTreeMap;

// Which bits of a slot index are fixed? Discard the values of those bits.
fn axes(set: u16) -> u8 {
    let mut common = 15;
    let mut any = 0;
    for slot in 0..16 {
        if set & (1 << slot) != 0 {
            common &= slot;
            any |= slot;
        }
    }
    common | (!any & 15)
}

const UNKNOWN: u8 = 16;
type Key = [u8; 4];
fn key(j: Job) -> Key {
    [j.camera, j.fixture, j.station, j.lane]
}

#[derive(Clone, Copy)]
struct Scene {
    entry: u8,
    views: [u8; 6],
}

// A message codes six views as base-12 digits (zero, one, two axes or
// unknown), preceded by the index of the axis fixed on entry.
// 4 * 12^6 fits in three bytes. Other shapes still work locally.
const DIGITS: [u8; 12] = [0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 12, UNKNOWN];
impl Scene {
    fn encode(self) -> Option<[u8; 3]> {
        if self.entry.count_ones() != 1 {
            return None;
        }
        let mut bits = self.entry.trailing_zeros();
        for view in self.views {
            bits = bits * 12 + DIGITS.iter().position(|&v| v == view)? as u32;
        }
        let [a, b, c, _] = bits.to_le_bytes();
        Some([a, b, c])
    }
    fn decode(a: u8, b: u8, c: u8) -> Option<Self> {
        let mut bits = u32::from_le_bytes([a, b, c, 0]);
        let mut views = [UNKNOWN; 6];
        for v in views.iter_mut().rev() {
            *v = DIGITS[(bits % 12) as usize];
            bits /= 12;
        }
        (bits < 4).then_some(Self {
            entry: 1 << bits,
            views,
        })
    }
}

// Practice suggests an untried view fixes zero, one or two of the three
// remaining axes with approximate weights 2:3:1. Use inclusion-exclusion
// to rank plans. These estimates never count as evidence for Locate.
fn chance(covered: u8, probes: i32) -> f64 {
    let missing = 4 - covered.count_ones();
    let one = (13f64 / 18.).powi(probes);
    let two = 0.5f64.powi(probes);
    match missing {
        0 => 1.,
        _ if probes == 0 => 0.,
        1 => 1. - one,
        2 => 1. - 2. * one + two,
        3 if probes == 1 => 0.,
        3 => 1. - 3. * one + 3. * two - (1f64 / 3.).powi(probes),
        _ => (1. - one).powi(4),
    }
}

#[derive(Default)]
pub struct Agent {
    learned: BTreeMap<Key, Scene>,
}
impl Agent {
    fn model(&self, job: Job, history: &[Step]) -> Scene {
        let entry = axes(job.initial);
        let mut views = [UNKNOWN; 6];
        if let Some(old) = self.learned.get(&key(job)) {
            // Discard stale predictions on the first contradiction.
            if old.entry == entry
                && history.iter().all(|s| {
                    let prediction = old.views[s.op as usize];
                    prediction == UNKNOWN || prediction == axes(s.reading)
                })
            {
                views = old.views;
            }
        }
        for s in history {
            views[s.op as usize] = axes(s.reading);
        }
        Scene { entry, views }
    }
}
impl Strategy for Agent {
    fn choose(&self, job: Job, history: &[Step]) -> Choice {
        let mut left = job.initial;
        let mut budget = job.budget;
        let mut used = 0u8;
        for s in history {
            left &= s.reading;
            budget -= COST[s.op as usize];
            used |= 1 << s.op;
        }
        if left.count_ones() == 1 {
            return Choice::Locate(left.trailing_zeros() as u8);
        }

        let views = self.model(job, history).views;
        let fixed = axes(left);
        let (mut best, mut price, mut plan) = (0.0, 0, 0);
        for subset in 1u8..64 {
            if subset & used != 0 {
                continue;
            }
            let (mut cost, mut covered, mut probes) = (0, fixed, 0);
            for i in 0..6 {
                if subset & (1 << i) == 0 {
                    continue;
                }
                cost += COST[i];
                if views[i] == UNKNOWN {
                    probes += 1;
                } else {
                    covered |= views[i];
                }
            }
            if cost > budget {
                continue;
            }
            let p = chance(covered, probes);
            if p > best || (p == best && cost < price) {
                (best, price, plan) = (p, cost, subset);
            }
        }
        // Check untried views first so their readings can change the plan.
        (0..6)
            .filter(|&i| plan & (1 << i) != 0)
            .min_by_key(|&i| (views[i] != UNKNOWN, COST[i]))
            .map_or(Choice::Assist, |i| Choice::Inspect(i as u8))
    }

    fn finish(&mut self, job: Job, history: &[Step], _result: Choice) {
        if !history.is_empty() {
            self.learned.insert(key(job), self.model(job, history));
        }
    }

    fn send(&self) -> Vec<u8> {
        // Group by camera and fixture. IDs are full bytes, with no assumed range.
        let mut out = vec![];
        let mut group = None;
        for (&[camera, fixture, station, lane], scene) in &self.learned {
            let Some([a, b, c]) = scene.encode() else {
                continue;
            };
            let offset = match group {
                Some((cam, fix, i)) if cam == camera && fix == fixture => i,
                _ => {
                    if out.len() + 8 > MESSAGE_BYTES {
                        break;
                    }
                    out.extend([camera, fixture, 0]);
                    let i = out.len() - 1;
                    group = Some((camera, fixture, i));
                    i
                }
            };
            if out.len() + 5 > MESSAGE_BYTES {
                break;
            }
            out[offset] += 1;
            out.extend([station, lane, a, b, c]);
        }
        out
    }
    fn receive(&mut self, mut data: &[u8]) {
        while let [camera, fixture, n, tail @ ..] = data {
            data = tail;
            for _ in 0..*n {
                let [station, lane, a, b, c, rest @ ..] = data else {
                    return;
                };
                data = rest;
                if let Some(scene) = Scene::decode(*a, *b, *c) {
                    self.learned
                        .insert([*camera, *fixture, *station, *lane], scene);
                }
            }
        }
    }
}
