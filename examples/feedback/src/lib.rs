//! One downstream application. All timestamps are synthetic nanoseconds.
#![forbid(unsafe_code)]

mod inspection;
mod plant;
pub use inspection::{Inspection, control_source};
pub use plant::{Motion, profile};

use plant::{Plant, Port};
use weftlark::*;
use weftlark_supervision::{Limits, Progress, Watch, WatchError};

const DT: u64 = 100_000_000;
const GOAL: i32 = 47;
fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}
fn one(x: i32) -> Values {
    Values::from_slice(&[x]).unwrap()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Case {
    Normal,
    Slip,
    Bias,
    Same,
    Calibration,
    Untraced,
    Missing,
    Held,
    Jam,
    JamHeld,
    Budget,
    Recover,
    Silent,
    Stale,
}

impl Case {
    pub const ALL: [Self; 14] = {
        use Case::*;
        [
            Normal,
            Slip,
            Bias,
            Same,
            Calibration,
            Untraced,
            Missing,
            Held,
            Jam,
            JamHeld,
            Budget,
            Recover,
            Silent,
            Stale,
        ]
    };
    pub fn name(self) -> &'static str {
        use Case::*;
        match self {
            Normal => "normal",
            Slip => "slip",
            Bias => "bias",
            Same => "same",
            Calibration => "calibration",
            Untraced => "untraced",
            Missing => "missing",
            Held => "held",
            Jam => "jam",
            JamHeld => "jam_held",
            Budget => "budget",
            Recover => "recover",
            Silent => "silent",
            Stale => "stale",
        }
    }
}

struct Servo(Skill);
impl LocalSkill for Servo {
    fn identity(&self) -> Skill {
        self.0
    }
    fn decide(&mut self, f: Frame<'_>) -> Choice {
        let clear = f.observation.filter(|o| o.clear);
        if let Some(advice) = f.advice {
            return match clear {
                Some(o) if advice.hint == id("recheck") => Choice::Resume(Resume {
                    request: advice.request,
                    sample: o.sample,
                }),
                _ => Choice::None,
            };
        }
        let Some(o) = clear else {
            return f
                .ask(id("visibility"), (f.now + 3 * DT).min(f.grant.deadline_ns))
                .unwrap_or(Choice::None);
        };
        let error = GOAL - o.values.as_slice()[0];
        if error == 0 {
            return Choice::Finish;
        }
        Choice::Propose(Proposal {
            seq: f.last_seq + 1,
            sample: o.sample,
            expires_ns: (f.now + 3 * DT).min(f.grant.deadline_ns),
            values: one(error.clamp(-10, 10)),
        })
    }
}

#[derive(Debug)]
pub enum RunError {
    Gate(Error),
    Monitor(WatchError),
}
impl From<Error> for RunError {
    fn from(error: Error) -> Self {
        Self::Gate(error)
    }
}
impl From<WatchError> for RunError {
    fn from(error: WatchError) -> Self {
        Self::Monitor(error)
    }
}

#[derive(Debug)]
pub struct Report {
    pub mm: i32,
    pub writes: u32,
    pub acks: u32,
    pub asks: u32,
    pub status: Status,
    pub inspection: Inspection,
    pub motion: Vec<Motion>,
}

/// Abort this simulated job on a bookkeeping or gate error. A real host must
/// also retain unresolved occupancy across process failures.
pub fn run(case: Case, audit: impl Audit) -> Result<Report, RunError> {
    let port = Port::default();
    let mut model = Plant {
        case,
        mm: 0,
        in_bounds: true,
        motion: Vec::new(),
    };
    let mut r = Resource::bind_with_audit(profile(), &port, audit)?;
    let p = *r.profile();
    let key = Key {
        resource: p.resource,
        task: id("place"),
        generation: 1,
    };
    r.receive(
        0,
        Role::Issuer,
        key,
        &Event::Delegate(Grant {
            profile: p.profile,
            epoch: p.epoch,
            context: p.context,
            skill: p.skill,
            goal: id("station47"),
            deadline_ns: 20 * DT,
            lower: one(-10),
            upper: one(10),
        }),
    )?;
    let mut counts = Counts::default();
    if let Err(error) = drive(&mut r, &mut model, &port, &mut counts) {
        if matches!(
            r.status().phase,
            Phase::Running | Phase::Waiting | Phase::Review
        ) {
            r.receive(r.last_time(), Role::Issuer, key, &Event::Revoke)?;
        }
        // No clearance or retry on an unexpected error.
        return Err(error);
    }
    let now = r.last_time() + 1;
    let inspection = inspection::inspect(&mut r, &model, &port, now)?;
    Ok(Report {
        mm: model.mm,
        writes: port.writes.get(),
        acks: counts.acks,
        asks: counts.asks,
        status: r.status(),
        inspection,
        motion: model.motion,
    })
}

#[derive(Default)]
struct Counts {
    acks: u32,
    asks: u32,
}

fn drive<A: Audit>(
    r: &mut Resource<&Port, A>,
    model: &mut Plant,
    port: &Port,
    counts: &mut Counts,
) -> Result<(), RunError> {
    let key = r.key();
    let mut servo = Servo(r.profile().skill);
    let limits = Limits {
        improvement: 1,
        max_misses: 3,
        max_writes: if model.case == Case::Budget { 2 } else { 12 },
    };
    let mut watch: Option<Watch> = None;
    // The finite grant also bounds silence. No early return on "no candidate".
    for sample in 1.. {
        let now = u64::from(sample - 1) * DT;
        model.advance(port, now);
        r.tick(now)?;
        match r.status().phase {
            Phase::Retiring => return Ok(()),
            Phase::Waiting => continue, // no reply, keep driving the clock
            Phase::Review | Phase::Running => {}
            _ => return Err(Error::WrongPhase.into()),
        }
        let o = model.observation(sample, now);
        r.receive(now, Role::Observer, key, &Event::Observe(o))?;
        if o.clear {
            let distance = u64::from(GOAL.abs_diff(o.values.as_slice()[0]));
            match &mut watch {
                None => {
                    watch = Some(Watch::new(
                        key,
                        &o,
                        distance,
                        limits,
                        now,
                        r.profile().ttl_ns,
                    )?)
                }
                Some(w) if w.state() == Progress::AwaitingFeedback => {
                    w.observe(key, &o, distance, now)?;
                }
                Some(_) => {}
            }
        }

        let reviewing = r.status().phase == Phase::Review;
        r.step(now, key, &mut servo)?;
        match r.status().phase {
            Phase::Retiring => return Ok(()),
            Phase::Waiting => {
                counts.asks += 1;
                if model.case != Case::Silent {
                    // A suggestion alone never reopens the port. Reobserve next tick.
                    let help = r.help().ok_or(Error::WrongRequest)?;
                    r.receive(
                        now,
                        Role::Advisor,
                        key,
                        &Event::Advise(Advice {
                            request: help.request.request,
                            context: help.context,
                            goal: help.goal,
                            hint: id("recheck"),
                        }),
                    )?;
                }
                continue;
            }
            Phase::Review => continue,
            Phase::Running if reviewing => {
                port.blocked.set(false); // accepted Resume in this simulation
                continue;
            }
            Phase::Running => {}
            _ => return Err(Error::WrongPhase.into()),
        }
        let Some(seq) = r.pending().map(|p| p.seq) else {
            continue;
        };
        let w = watch.as_mut().ok_or(WatchError::UnusableSample)?;
        if w.state() != Progress::Ready {
            r.receive(now, Role::Issuer, key, &Event::Revoke)?;
            return Ok(());
        }

        let commit_at = if model.case == Case::Stale && sample == 1 {
            now + DT
        } else {
            now
        };
        let write = match r.receive(commit_at, Role::Writer, key, &Event::Commit(seq)) {
            Ok(Some(write)) => write,
            Err(Error::StaleSample | Error::InvalidWindow) => continue, // new observation and seq
            Err(error) => return Err(error.into()),
            Ok(None) => return Err(Error::NoDispatch.into()),
        };
        w.committed(&write)?;
        r.receive(commit_at, Role::Device, key, &Event::Ack(write.seq))?;
        counts.acks += 1;
        // Only the next iteration advances the plant and observes the effect.
    }
    unreachable!("the simulated clock crosses the finite grant deadline")
}
