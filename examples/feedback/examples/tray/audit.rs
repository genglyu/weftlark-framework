//! Post-study treatment. Keep both submitted programs intact. The host can
//! buy an optional calibration read on the first intended handoff of a job.
//! Assistance remains available separately. No observer sees the hidden map.
use super::api::*;
use std::collections::BTreeMap;
use weftlark::Id;
use weftlark_supervision::reconsideration::*;

struct Site {
    scope: Scope,
    review: Review,
    sequence: u64,
    clock: u64,
    last_read: [u64; 6],
}

pub struct Audit {
    sites: BTreeMap<(u8, u8), Site>,
    receiver: Id,
    max_deferrals: u64,
    epoch: usize,
}

impl Audit {
    pub fn new(receiver: usize, max_deferrals: u64) -> Self {
        Self {
            sites: BTreeMap::new(),
            receiver: Id::handle(receiver),
            max_deferrals,
            epoch: 0,
        }
    }

    /// One active configuration per station and lane. A visible change drops
    /// all local credit. Each trial has its own clock and receiver namespace.
    fn site(&mut self, j: Job) -> &mut Site {
        let context = Id::new(&format!(
            "{}.{}.{}.{}.{}",
            j.camera, j.fixture, j.station, j.lane, j.budget
        ))
        .unwrap();
        let key = (j.station, j.lane);
        if self
            .sites
            .get(&key)
            .is_some_and(|s| s.scope.context != context)
        {
            self.sites.remove(&key);
        }
        self.sites.entry(key).or_insert_with(|| {
            self.epoch += 1;
            let scope = Scope {
                receiver: self.receiver,
                question: Id::new("calibrate").unwrap(),
                method: Id::new("least-recent").unwrap(),
                context,
                epoch: Id::handle(self.epoch),
            };
            // Logical time advances with each eligible opportunity. The trial
            // visits a site eight times, so only the count can expire here.
            let mut review = Review::new(Plan {
                scope,
                max_deferrals: self.max_deferrals,
                ttl_ns: 9,
            })
            .unwrap();
            assert_eq!(review.apply(Some(scope), 0, Event::Peer), Reply::Hint);
            Site {
                scope,
                review,
                sequence: 0,
                clock: 0,
                last_read: [0; 6],
            }
        })
    }

    pub fn oldest(&mut self, job: Job, steps: &[Step], left: u8) -> Option<u8> {
        let site = self.site(job);
        (0..COST.len())
            .filter(|&i| COST[i] <= left && !steps.iter().any(|s| usize::from(s.op) == i))
            .min_by_key(|&i| (site.last_read[i], i))
            .map(|i| i as u8)
    }

    pub fn propose(&mut self, job: Job, op: u8) -> Option<u8> {
        let site = self.site(job);
        site.sequence += 1;
        let event = Event::Offer {
            seq: site.sequence,
            guard: Guard::Optional,
        };
        match site.review.apply(Some(site.scope), site.sequence, event) {
            Reply::Defer => None,
            Reply::Recheck => Some(op),
            other => panic!("invalid audit opportunity {other:?}"),
        }
    }

    pub fn read(&mut self, job: Job, op: u8, extra: bool, narrowed: bool) {
        let site = self.site(job);
        site.clock += 1;
        site.last_read[usize::from(op)] = site.clock;
        if extra {
            let effect = if narrowed {
                Effect::Useful
            } else {
                Effect::Flat
            };
            let event = Event::Local {
                seq: site.sequence,
                sampled_ns: site.sequence,
                effect,
            };
            let expected = if narrowed {
                Reply::Cleared
            } else {
                Reply::Recorded
            };
            assert_eq!(
                site.review.apply(Some(site.scope), site.sequence, event),
                expected
            );
        }
    }
}
