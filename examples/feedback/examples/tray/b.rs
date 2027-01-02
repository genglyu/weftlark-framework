use crate::api::*;
use std::{cmp::Reverse, collections::BTreeMap};

// The 16 grid numbers have four binary coordinates. Remember what a
// check distinguishes, never which side of the partition the tray was on.
fn fixed(slots: u16) -> u8 {
    let mut bits = 0;
    for (i, side) in [0x5555, 0x3333, 0x0f0f, 0x00ff].into_iter().enumerate() {
        if slots & side == 0 || slots & side == slots {
            bits |= 1 << i;
        }
    }
    bits
}

type Key = [u8; 5];

fn key(j: Job) -> Key {
    [j.camera, j.fixture, j.lane, j.station, fixed(j.initial)]
}

// The initial partition in practice always fixes at least one bit. If
// a new task has no such bit, a full four-bit gain is left uncached.
const UNSEEN: u8 = 0b1111;
type Profile = [u8; 6];

#[derive(Default)]
pub struct Agent {
    profiles: BTreeMap<Key, (Profile, u64)>,
    epoch: u64,
}

impl Agent {
    // One contradiction invalidates this context. Other contexts still
    // guide planning, but a negative prediction needs a fresh probe.
    fn profile(&self, j: Job, history: &[Step]) -> (Profile, bool) {
        let old = self.profiles.get(&key(j)).map_or([UNSEEN; 6], |v| v.0);
        if history.iter().any(|s| {
            let expected = old[s.op as usize];
            expected != UNSEEN && expected != (fixed(s.reading) & !fixed(j.initial))
        }) {
            return ([UNSEEN; 6], true);
        }
        (old, false)
    }
}
impl Strategy for Agent {
    fn choose(&self, job: Job, history: &[Step]) -> Choice {
        let mut slots = job.initial;
        let mut left = job.budget.min(LIMIT);
        let mut used = 0;
        for s in history {
            slots &= s.reading;
            left -= COST[s.op as usize];
            used |= 1 << s.op;
        }
        if slots.count_ones() == 1 {
            return Choice::Locate(slots.trailing_zeros() as u8);
        }

        if slots == 0 || left < COST[0] {
            return Choice::Assist;
        }

        let (known, _) = self.profile(job, history);
        let now = fixed(slots);
        // All subsets are small enough to enumerate. Execute a single
        // check and replan from the actual intersection on every call.
        let mut best = None;
        for plan in 1u8..64 {
            if plan & used != 0 {
                continue;
            }
            let (mut price, mut coverage, mut unseen) = (0, now, 0i32);
            let mut first_unseen = None;
            for i in 0..6 {
                if plan & (1 << i) == 0 {
                    continue;
                }
                price += COST[i];
                if known[i] == UNSEEN {
                    unseen += 1;
                    first_unseen.get_or_insert(i as u8);
                } else {
                    coverage |= known[i];
                }
            }
            if price > left {
                continue;
            }
            let missing = 4 - coverage.count_ones() as i32;
            if missing != 0 && unseen == 0 {
                continue;
            }
            // Prefer the cheapest known solution. For incomplete maps favour
            // covering another dimension over adding another unknown check.
            let value = if missing == 0 {
                100
            } else {
                3 * unseen - 4 * missing
            };
            let op = first_unseen.unwrap_or(plan.trailing_zeros() as u8);
            best = best.max(Some((value, Reverse(price), Reverse(op))));
        }
        // After transfer or a contradictory observation, check a cheap
        // prediction before declining a job based entirely on old evidence.
        if best.is_none()
            && history.is_empty()
            && self
                .profiles
                .get(&key(job))
                .is_some_and(|v| v.1 < self.epoch)
        {
            let probe = (0..6)
                .find(|&i| known[i] != 0 && known[i] != UNSEEN && COST[i] <= left.min(2))
                .unwrap_or(0);
            return Choice::Inspect(probe as u8);
        }
        best.map_or(Choice::Assist, |(_, _, Reverse(op))| Choice::Inspect(op))
    }

    fn finish(&mut self, job: Job, history: &[Step], _result: Choice) {
        if history.is_empty() {
            return;
        }
        let (mut p, changed) = self.profile(job, history);
        self.epoch += u64::from(changed);
        for s in history {
            p[s.op as usize] = fixed(s.reading) & !fixed(job.initial);
        }
        self.profiles.insert(key(job), (p, self.epoch));
    }

    // Reuse common prefixes of the sorted equipment and site identifiers.
    // A header stores the prefix length and initial partition, followed by
    // the remaining IDs and one four-bit coordinate mask per check.
    fn send(&self) -> Vec<u8> {
        let mut out = Vec::new();
        let mut prev = [0u8; 5];
        for (&k, (p, _)) in &self.profiles {
            let n = prev[..4]
                .iter()
                .zip(k)
                .take_while(|(a, b)| **a == *b)
                .count();
            if out.len() + 8 - n > MESSAGE_BYTES {
                break;
            }
            out.push((n as u8) << 4 | k[4]);
            out.extend_from_slice(&k[n..4]);
            for pair in p.as_chunks::<2>().0 {
                out.push(pair[0] | pair[1] << 4);
            }
            prev = k;
        }
        out
    }

    fn receive(&mut self, mut data: &[u8]) {
        if data.len() > MESSAGE_BYTES {
            return;
        }
        self.epoch += 1;
        let mut k = [0; 5];
        while let Some((&head, rest)) = data.split_first() {
            let n = (head >> 4) as usize;
            if n > 4 || rest.len() < 7 - n {
                return;
            }
            k[4] = head & 15;
            k[n..4].copy_from_slice(&rest[..4 - n]);
            let mut p = [0; 6];
            for (i, &pair) in rest[4 - n..7 - n].iter().enumerate() {
                p[2 * i] = pair & 15;
                p[2 * i + 1] = pair >> 4;
            }
            self.profiles.entry(k).or_insert((p, 0));
            data = &rest[7 - n..];
        }
    }
}
