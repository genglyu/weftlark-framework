//! Two synthetic local skills sharing one advisor. All writes go to memory.
#![forbid(unsafe_code)]
use weftlark::*;
const WIDTH: usize = 32;

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}
fn values(data: &[i32]) -> Values {
    Values::from_slice(data).unwrap()
}
#[derive(Default)]
struct Device {
    writes: u32,
}
impl Platform for Device {
    fn try_write(&mut self, w: Write) -> bool {
        assert_eq!(w.seq, self.writes + 1);
        self.writes += 1;
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

type Registry2 = Registry<Device, 2>;
struct Program {
    skill: Skill,
    delay: u64,
    table: [Values; 3],
}
impl LocalSkill for Program {
    fn identity(&self) -> Skill {
        self.skill
    }
    fn decide(&mut self, f: Frame<'_>) -> Choice {
        if !f.observation.is_some_and(|o| o.clear) {
            if f.advice.is_some() {
                return Choice::None;
            }
            // If a request cannot be formed, retire this local program.
            // The host still has to verify the outcome and physical exit.
            return f
                .ask(id("check_scene"), f.now.saturating_add(self.delay))
                .unwrap_or(Choice::Finish);
        }
        let sample = f.observation.unwrap().sample;
        if let Some(advice) = f.advice {
            if advice.hint != id("recheck") {
                return Choice::Finish;
            }
            return Choice::Resume(Resume {
                request: advice.request,
                sample,
            });
        }
        match self.table.get(f.last_seq as usize) {
            Some(&v) => Choice::Propose(Proposal {
                seq: f.last_seq + 1,
                sample,
                expires_ns: f.now + 8,
                values: v,
            }),
            None => Choice::Finish,
        }
    }
}

struct Job {
    idx: usize,
    name: &'static str,
    key: Key,
    goal: Id,
    program: Program,
    observation: Values,
    stamp: Stamp,
}
impl Job {
    fn new(r: &mut Registry2, hand: bool) -> Self {
        let (name, task, goal, frame, context, profile, skill, revision, mode, criterion, delay, n) =
            if hand {
                (
                    "hand", "T21", "grip", "palm", "cal.5", "hand.1", "pinch", "4", "position",
                    "grip.1", 18, 2,
                )
            } else {
                (
                    "base",
                    "T42",
                    "K",
                    "body",
                    "M12",
                    "base.1",
                    "dock",
                    "1",
                    "velocity",
                    "station.1",
                    35,
                    1,
                )
            };
        let skill = Skill {
            name: id(skill),
            revision: id(revision),
            mode: id(mode),
            criterion: id(criterion),
        };
        let key = Key {
            resource: id(name),
            task: id(task),
            generation: 7,
        };
        let goal = id(goal);
        let mut axes = [Axis::default(); WIDTH];
        let table = if hand {
            for (i, a) in ["index", "thumb"].into_iter().enumerate() {
                axes[i] = Axis {
                    name: id(a),
                    unit: id("mrad"),
                    min: 0,
                    max: 1800,
                    max_step: 100,
                    initial: 0,
                }
            }
            [values(&[30, 40]), values(&[70, 80]), values(&[75, 85])]
        } else {
            axes[0] = Axis {
                name: id("forward"),
                unit: id("mm_s"),
                min: -100,
                max: 100,
                max_step: 20,
                initial: 0,
            };
            [values(&[10]), values(&[20]), values(&[0])]
        };
        let p = Profile {
            resource: key.resource,
            profile: id(profile),
            clock: id("mono"),
            frame: id(frame),
            context: id(context),
            epoch: 3,
            floor: 6,
            skill,
            tick_ns: 2,
            ttl_ns: 10,
            axes: Axes::from_slice(&axes[..n]).unwrap(),
            inputs: Axes::collect(axes[..n].iter().map(|a| Signal {
                name: a.name,
                unit: a.unit,
            }))
            .unwrap(),
        };
        let idx = r.register(p, Device::default()).unwrap();
        let (lower, upper) = if hand {
            (values(&[0, 0]), values(&[500, 500]))
        } else {
            (values(&[-50]), values(&[50]))
        };
        let g = Grant {
            profile: p.profile,
            epoch: p.epoch,
            context: p.context,
            skill,
            goal,
            deadline_ns: 120,
            lower,
            upper,
        };
        let job = Job {
            idx,
            name,
            key,
            goal,
            program: Program {
                skill,
                delay,
                table,
            },
            observation: values(&[0, 0][..n]),
            stamp: Stamp {
                context: p.context,
                clock: p.clock,
                ..Stamp::default()
            },
        };
        job.send(r, 0, Event::Delegate(g));
        job
    }
    fn send(&self, r: &mut Registry2, t: u64, event: Event) {
        let result = r
            .lane(self.idx)
            .unwrap()
            .receive(t, event.role(), self.key, &event)
            .unwrap();
        assert_eq!(matches!(event, Event::Commit(_)), result.is_some());
    }
    fn sense(&self, r: &mut Registry2, t: u64, sample: u32, clear: bool) {
        self.send(
            r,
            t,
            Event::Observe(Observe {
                stamp: Stamp {
                    sampled_ns: t,
                    ..self.stamp
                },
                sample,
                clear,
                values: self.observation,
            }),
        );
    }
    fn plan(&mut self, r: &mut Registry2, t: u64) {
        r.lane(self.idx)
            .unwrap()
            .step(t, self.key, &mut self.program)
            .unwrap();
    }
    fn write(&self, r: &mut Registry2, t: u64, seq: u32) {
        assert_eq!(r.lane(self.idx).unwrap().pending().unwrap().seq, seq);
        self.send(r, t, Event::Commit(seq));
        self.send(r, t, Event::Ack(seq));
    }
    fn assist(&mut self, r: &mut Registry2, t: u64) {
        let h = r.select::<1>(t).unwrap()[0].unwrap();
        assert_eq!(h.key, self.key);
        println!("advisor selected {}", self.name);
        self.send(
            r,
            t,
            Event::Advise(Advice {
                request: h.request.request,
                context: h.context,
                goal: h.goal,
                hint: id("recheck"),
            }),
        );
        self.sense(r, t + 1, 3, true);
        self.plan(r, t + 1);
        assert_eq!(r.lane(self.idx).unwrap().status().phase, Phase::Running);
        self.plan(r, t + 2);
        self.write(r, t + 3, 2);
    }
    fn conclude(&self, r: &mut Registry2, target: Grade) {
        self.send(r, 30, Event::Finish);
        self.send(
            r,
            31,
            Event::Effect(Effect {
                stamp: Stamp {
                    sampled_ns: 31,
                    ..self.stamp
                },
                proof: 1,
                exited: true,
            }),
        );
        self.send(
            r,
            31,
            Event::Verify(Assessment {
                proof: 1,
                criterion: self.program.skill.criterion,
                goal: self.goal,
                target,
                constraints: Grade::Pass,
                history: Grade::Pass,
            }),
        );
        self.send(r, 31, Event::Exit(1));
        let s = r.lane(self.idx).unwrap().status();
        assert_eq!(s.phase, Phase::Closed);
        assert_eq!(
            s.outcome,
            if target == Grade::Pass {
                Outcome::Success
            } else {
                Outcome::Unknown
            }
        );
        println!("{} {} {}", self.name, s.phase, s.outcome);
    }
}
fn main() {
    let mut r = Registry2::default();
    let mut base = Job::new(&mut r, false);
    let mut hand = Job::new(&mut r, true);
    for j in [&mut base, &mut hand] {
        j.sense(&mut r, 1, 1, true);
        j.plan(&mut r, 1);
        j.write(&mut r, 2, 1);
        j.sense(&mut r, 7, 2, false);
        j.plan(&mut r, 7);
        assert_eq!(r.lane(j.idx).unwrap().status().phase, Phase::Waiting);
    }
    hand.assist(&mut r, 9);
    base.assist(&mut r, 15);
    for j in [&mut base, &mut hand] {
        j.sense(&mut r, 22, 4, true);
        j.plan(&mut r, 22);
        j.write(&mut r, 23, 3);
        assert_eq!(r.lane(j.idx).unwrap().status().outcome, Outcome::Unknown);
    }
    base.conclude(&mut r, Grade::Pass);
    hand.conclude(&mut r, Grade::Unknown);
}
