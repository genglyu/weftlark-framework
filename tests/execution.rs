//! Direct API tests for behavior outside the single-resource JSON Lines profile.
mod common;
use common::{id, setup};
use weftlark::*;

#[derive(Default)]
struct Memory {
    writes: Vec<Write>,
    stops: Vec<(u64, Phase, Cause)>,
}
impl Platform for Memory {
    fn try_write(&mut self, w: Write) -> bool {
        self.writes.push(w);
        true
    }
    fn barrier(&mut self, _: Key, t: u64, phase: Phase, cause: Cause) {
        self.stops.push((t, phase, cause));
    }
}

struct Refusing;
impl Platform for Refusing {
    fn try_write(&mut self, _: Write) -> bool {
        false
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

type Record = (Input, Event, Status, Check<Option<Write>>);
#[derive(Default)]
struct Journal(Vec<Record>);
impl Audit for Journal {
    fn record(&mut self, i: Input, e: &Event, s: Status, r: &Check<Option<Write>>) {
        self.0.push((i, *e, s, *r));
    }
}
fn sample(p: Profile, n: u32, t: u64) -> Event {
    Event::Observe(Observe {
        stamp: Stamp {
            context: p.context,
            clock: p.clock,
            sampled_ns: t,
            error_ns: 0,
        },
        sample: n,
        clear: true,
        values: Values::from_slice(&[0]).unwrap(),
    })
}

fn ask(until_ns: u64) -> Ask {
    Ask {
        request: 1,
        reason: id("inspect"),
        until_ns,
    }
}

fn propose(value: i32) -> Event {
    Event::Propose(Proposal {
        seq: 1,
        sample: 1,
        expires_ns: 10,
        values: Values::from_slice(&[value]).unwrap(),
    })
}

#[test]
fn stable_ties_after_displacement_and_custom_priority() {
    let mut r = Registry::<_, 3>::default();
    for (name, due) in [("arm", 40), ("base", 40), ("hand", 30)] {
        let (p, k, g) = setup(name);
        let index = r.register(p, Memory::default()).unwrap();
        assert_eq!(r.find(k.resource), Some(index));
        let lane = r.lane(index).unwrap();
        lane.receive(1, Role::Issuer, k, &Event::Delegate(g))
            .unwrap();
        lane.receive(2, Role::Provider, k, &Event::Ask(ask(due)))
            .unwrap();
    }
    assert_eq!(
        r.register(setup("new").0, Memory::default()),
        Err(Error::Capacity)
    );
    assert!(r.lane(3).is_none());
    assert_eq!(r.find(id("other")), None);
    let names = |pair: [Option<Help>; 2]| pair.map(|item| item.unwrap().key.resource);
    assert_eq!(names(r.select(3).unwrap()), [id("hand"), id("arm")]);
    assert_eq!(
        names(
            r.select_by(4, |a, b| a.request.until_ns > b.request.until_ns)
                .unwrap()
        ),
        [id("arm"), id("base")]
    );
    assert_eq!(names(r.select(30).unwrap()), [id("arm"), id("base")]);
    assert_eq!(r.select::<2>(40).unwrap(), [None, None]);
    assert_eq!(r.select::<1>(u64::MAX), Err(Error::InvalidEvent));
}

#[test]
fn different_drivers_share_one_clock_but_never_writes() {
    let mut m = Memory::default();
    let mut reject = Refusing;
    let mut first = Journal::default();
    let mut second = Journal::default();
    let mut r = Registry::<&mut dyn Platform, 2, &mut dyn Audit>::default();
    let a = r
        .register_with_audit(setup("base").0, &mut m, &mut first)
        .unwrap();
    let b = r
        .register_with_audit(setup("hand").0, &mut reject, &mut second)
        .unwrap();
    for (idx, name) in [(a, "base"), (b, "hand")] {
        let (p, k, g) = setup(name);
        let lane = r.lane(idx).unwrap();
        assert_eq!(lane.deadline(), None);
        lane.receive(0, Role::Issuer, k, &Event::Delegate(g))
            .unwrap();
        assert_eq!(lane.deadline(), Some(120));
        lane.receive(1, Role::Observer, k, &sample(p, 1, 1))
            .unwrap();
        lane.receive(2, Role::Provider, k, &propose(10)).unwrap();
        assert_eq!(
            lane.receive(3, Role::Advisor, k, &Event::Commit(1)),
            Err(Error::WrongRole)
        );
        let result = lane.receive(3, Role::Writer, k, &Event::Commit(1));
        if idx == a {
            assert_eq!(result.unwrap().unwrap().values.as_slice(), &[10]);
        } else {
            assert_eq!(result, Err(Error::WriteFailed));
            assert_eq!(lane.status().cause, Cause::WriteFailed);
            assert_eq!(lane.deadline(), None);
        }
        assert!(lane.pending().is_none());
    }
    assert_eq!(m.writes.len(), 1);
    assert_eq!(first.0.len(), 5);
    assert_eq!(first.0[3].3, Err(Error::WrongRole));
    assert_eq!(first.0[4].3, Ok(Some(m.writes[0])));
    assert_eq!(second.0[4].0.key.resource, id("hand"));
    assert_eq!(second.0[4].2.cause, Cause::WriteFailed);
    assert_eq!(second.0[4].3, Err(Error::WriteFailed));
}

#[test]
fn role_errors_can_advance_time_but_format_and_scope_errors_cannot() {
    let (p, k, g) = setup("arm");
    let mut log = Journal::default();
    let mut sink = Memory::default();
    let mut r = Resource::bind_with_audit(p, &mut sink, &mut log).unwrap();
    r.receive(0, Role::Issuer, k, &Event::Delegate(g)).unwrap();
    assert_eq!(
        r.receive(120, Role::Writer, k, &Event::Commit(0)),
        Err(Error::InvalidEvent)
    );
    assert_eq!(r.tick(u64::MAX), Err(Error::InvalidEvent));
    assert_eq!(r.status().phase, Phase::Running);
    let scope = Scope::new(World::Physical, id("live")).unwrap();
    let origin = Origin {
        world: World::Physical,
        run: id("live"),
        source: Source::Local,
    };
    scope.check_configure(origin).unwrap();
    for source in [
        Source::Truth,
        Source::Forecast,
        Source::Replay,
        Source::Receipt,
        Source::Local,
    ] {
        assert_eq!(
            scope.check(Origin { source, ..origin }, &sample(p, 1, 120)),
            Err(Error::WrongSource)
        );
    }
    assert_eq!(
        scope.validate(Origin {
            world: World::Simulation,
            run: id("other"),
            ..origin
        }),
        Err(Error::WrongWorld)
    );
    assert_eq!(
        scope.validate(Origin {
            run: id("other"),
            ..origin
        }),
        Err(Error::WrongRun)
    );
    assert_eq!(
        scope.validate(Origin {
            run: Id::default(),
            ..origin
        }),
        Err(Error::InvalidScope)
    );
    let measurement = Origin {
        source: Source::Measurement,
        ..origin
    };
    scope.check(measurement, &sample(p, 1, 2)).unwrap();
    r.receive(2, Role::Observer, k, &sample(p, 1, 2)).unwrap();
    assert_eq!(r.tick(1), Err(Error::ClockRegression));
    assert_eq!(
        r.receive(120, Role::Observer, k, &Event::Commit(1)),
        Err(Error::WrongRole)
    );
    assert_eq!(r.status().cause, Cause::Expired);
    assert_eq!(sink.stops, [(120, Phase::Retiring, Cause::Expired)]);
    assert_eq!(log.0.len(), 6);
    assert_eq!(log.0[2].1, Event::Tick);
    assert_eq!(log.0[5].2.phase, Phase::Retiring);
}

#[test]
fn numeric_edges_and_invalid_dimensions_never_wrap_or_truncate() {
    let max_id = "a".repeat(32);
    assert_eq!(id(&max_id).as_str(), max_id);
    for invalid in ["", "a ", "ß", "a/b", "a\0b"] {
        assert_eq!(Id::new(invalid), Err(Error::InvalidEvent));
    }
    assert_eq!(Id::new(&"a".repeat(33)), Err(Error::Capacity));
    assert!(Values::<1>::from_slice(&[]).unwrap().is_empty());
    assert_eq!(Values::<32>::from_slice(&[1; 33]), Err(Error::Capacity));
    let (mut p, k, mut g) = setup("arm");
    let axis = p.axes.as_slice()[0];
    let dup = Profile {
        axes: Axes::from_slice(&[axis; 2]).unwrap(),
        ..p
    };
    assert!(dup.well_formed() && !dup.valid());
    assert!(matches!(
        Resource::bind(dup, Memory::default()),
        Err(Error::InvalidProfile)
    ));
    p.axes.as_mut_slice()[0] = Axis {
        min: i32::MIN,
        initial: i32::MIN,
        max: i32::MAX,
        max_step: i32::MAX,
        ..axis
    };
    g.lower = Values::from_slice(&[i32::MIN]).unwrap();
    g.upper = Values::from_slice(&[i32::MAX]).unwrap();
    p.ttl_ns = MAX_TIME;
    g.deadline_ns = MAX_TIME;
    let mut r = Resource::bind(p, Memory::default()).unwrap();
    r.receive(0, Role::Issuer, k, &Event::Delegate(g)).unwrap();
    r.receive(1, Role::Observer, k, &sample(p, 1, 1)).unwrap();
    assert_eq!(
        r.receive(2, Role::Provider, k, &propose(i32::MAX)),
        Err(Error::StepLimit)
    );
    let mut e = sample(p, 2, MAX_TIME);
    if let Event::Observe(o) = &mut e {
        o.stamp.error_ns = MAX_TIME;
    }
    assert_eq!(
        r.receive(MAX_TIME - 1, Role::Observer, k, &e),
        Err(Error::UnavailableSample)
    );
    assert_eq!(
        r.receive(MAX_TIME - 1, Role::Provider, k, &propose(i32::MIN)),
        Err(Error::InvalidWindow)
    );
    r.tick(MAX_TIME).unwrap();
    assert_eq!(r.status().cause, Cause::Expired);
}

#[test]
fn commit_rechecks_the_entire_window_and_veto_clears_pending() {
    let (p, k, g) = setup("arm");
    let mut m = Memory::default();
    let mut r = Resource::bind(p, &mut m).unwrap();
    r.receive(0, Role::Issuer, k, &Event::Delegate(g)).unwrap();
    r.receive(1, Role::Observer, k, &sample(p, 1, 1)).unwrap();
    r.receive(2, Role::Provider, k, &propose(10)).unwrap();
    // With a 2 ns tick the end must be strictly before expiry at 10.
    assert_eq!(
        r.receive(8, Role::Writer, k, &Event::Commit(1)),
        Err(Error::InvalidWindow)
    );
    r.receive(8, Role::Platform, k, &Event::Veto(true)).unwrap();
    assert!(r.pending().is_none());
    assert_eq!(
        r.receive(8, Role::Writer, k, &Event::Commit(1)),
        Err(Error::WrongPhase)
    );
    assert_eq!(m.stops, [(8, Phase::Retiring, Cause::Vetoed)]);
    assert!(m.writes.is_empty());
}

#[test]
fn confirmed_failure_and_a_platform_veto_have_different_effects() {
    for veto in [false, true] {
        let (p, k, g) = setup("arm");
        let mut sink = Memory::default();
        let mut r = Resource::bind(p, &mut sink).unwrap();
        r.receive(0, Role::Issuer, k, &Event::Delegate(g)).unwrap();
        r.receive(1, Role::Observer, k, &sample(p, 1, 1)).unwrap();
        r.receive(2, Role::Provider, k, &propose(10)).unwrap();
        let proof = Effect {
            stamp: Stamp {
                clock: p.clock,
                context: p.context,
                sampled_ns: 2,
                error_ns: 0,
            },
            proof: 1,
            exited: false,
        };
        r.receive(2, Role::Observer, k, &Event::Effect(proof))
            .unwrap();
        r.receive(2, Role::Verifier, k, &Event::Violation(1))
            .unwrap();
        assert_eq!(r.status().phase, Phase::Running);
        assert_eq!(r.status().outcome, Outcome::Failure);
        if veto {
            r.receive(2, Role::Platform, k, &Event::Veto(true)).unwrap();
        }
        let reply = r.receive(2, Role::Writer, k, &Event::Commit(1));
        assert_eq!(r.status().outcome, Outcome::Failure);
        if veto {
            assert_eq!(reply, Err(Error::WrongPhase));
            assert!(sink.writes.is_empty());
        } else {
            assert_eq!(sink.writes, [reply.unwrap().unwrap()]);
        }
    }
}

struct RecordedSkill {
    skill: Skill,
    calls: u32,
}
impl LocalSkill for RecordedSkill {
    fn identity(&self) -> Skill {
        self.skill
    }
    fn decide(&mut self, f: Frame<'_>) -> Choice {
        self.calls += 1;
        match self.calls {
            1 => {
                assert!(f.observation.is_none());
                Choice::Ask(ask(80))
            }
            2 | 3 => {
                assert_eq!(f.advice.unwrap().hint, id("inspect"));
                assert_eq!(f.last_request, 1);
                Choice::Resume(Resume {
                    request: 1,
                    sample: f.observation.unwrap().sample,
                })
            }
            4 => {
                assert!(f.advice.is_none());
                Choice::Propose(Proposal {
                    seq: 1,
                    sample: f.observation.unwrap().sample,
                    expires_ns: 25,
                    values: Values::from_slice(&[10]).unwrap(),
                })
            }
            5 => {
                assert_eq!(f.previous.as_slice(), &[10]);
                assert_eq!((f.last_seq, f.last_request), (0, 0));
                assert!(f.observation.is_none() && f.advice.is_none());
                Choice::None
            }
            _ => panic!(),
        }
    }
}

#[test]
fn skill_only_resumes_on_new_measurement_and_preserves_committed_values() {
    let (p, key, grant) = setup("base");
    let mut memory = Memory::default();
    let mut r = Resource::bind(p, &mut memory).unwrap();
    r.receive(0, Role::Issuer, key, &Event::Delegate(grant))
        .unwrap();
    r.receive(1, Role::Observer, key, &sample(p, 1, 1)).unwrap();
    let mut skill = RecordedSkill {
        skill: Skill {
            revision: id("wrong"),
            ..p.skill
        },
        calls: 0,
    };
    assert_eq!(r.step(11, key, &mut skill), Err(Error::Unsupported));
    assert_eq!(skill.calls, 0);
    skill.skill = p.skill;
    r.step(11, key, &mut skill).unwrap(); // The first sample has expired.
    assert_eq!(r.deadline(), Some(80));
    assert!(r.help().is_some());
    let a = Advice {
        request: 1,
        context: p.context,
        goal: grant.goal,
        hint: id("inspect"),
    };
    r.receive(12, Role::Advisor, key, &Event::Advise(a))
        .unwrap();
    assert!(r.help().is_none());
    assert_eq!(r.deadline(), Some(80));
    r.receive(12, Role::Observer, key, &sample(p, 2, 12))
        .unwrap();
    assert_eq!(r.step(12, key, &mut skill), Err(Error::Reobserve));
    r.receive(13, Role::Observer, key, &sample(p, 3, 13))
        .unwrap();
    r.step(13, key, &mut skill).unwrap();
    assert_eq!(r.deadline(), Some(grant.deadline_ns));
    assert!(r.pending().is_none());
    r.step(14, key, &mut skill).unwrap();
    r.receive(15, Role::Writer, key, &Event::Commit(1)).unwrap();
    r.receive(15, Role::Issuer, key, &Event::Revoke).unwrap();
    r.receive(
        17,
        Role::Observer,
        key,
        &Event::Effect(Effect {
            stamp: Stamp {
                clock: p.clock,
                context: p.context,
                sampled_ns: 17,
                error_ns: 0,
            },
            proof: 1,
            exited: true,
        }),
    )
    .unwrap();
    r.receive(17, Role::Platform, key, &Event::Exit(1)).unwrap();
    let next = Key {
        generation: 8,
        ..key
    };
    r.receive(18, Role::Issuer, next, &Event::Delegate(grant))
        .unwrap();
    assert_eq!(r.step(19, key, &mut skill), Err(Error::WrongGeneration));
    r.step(19, next, &mut skill).unwrap();
    assert_eq!(skill.calls, 5);
    assert_eq!(memory.writes.len(), 1);
    assert_eq!(
        memory.stops,
        [
            (11, Phase::Waiting, Cause::None),
            (15, Phase::Retiring, Cause::Revoked)
        ]
    );
}

#[test]
fn frame_ask_checks_reason_deadline_and_request_exhaustion() {
    let (p, key, grant) = setup("arm");
    let previous = Values::from_slice(&[0]).unwrap();
    let mut f = Frame {
        profile: &p,
        key,
        grant: &grant,
        previous: &previous,
        now: 10,
        last_seq: 7,
        last_request: 41,
        observation: None,
        advice: None,
    };
    match f.ask(id("inspect"), 120).unwrap() {
        Choice::Ask(q) => assert_eq!((q.request, q.reason, q.until_ns), (42, id("inspect"), 120)),
        _ => panic!("expected ask"),
    }
    assert!(matches!(f.ask(Id::default(), 20), Err(Error::InvalidEvent)));
    for due in [0, 9, 10, 121, MAX_TIME] {
        assert!(matches!(
            f.ask(id("inspect"), due),
            Err(Error::InvalidWindow)
        ));
    }
    f.last_request = u32::MAX;
    assert!(matches!(f.ask(id("inspect"), 20), Err(Error::RequestOrder)));
    f.last_request = u32::MAX - 1;
    assert!(matches!(
        f.ask(id("inspect"), 11),
        Ok(Choice::Ask(Ask {
            request: u32::MAX,
            ..
        }))
    ));
    let advice = Advice {
        request: 1,
        context: p.context,
        goal: grant.goal,
        hint: id("inspect"),
    };
    f.advice = Some(&advice);
    assert!(matches!(f.ask(id("inspect"), 20), Err(Error::WrongPhase)));
}

struct AskingSkill {
    skill: Skill,
}
impl LocalSkill for AskingSkill {
    fn identity(&self) -> Skill {
        self.skill
    }
    fn decide(&mut self, f: Frame<'_>) -> Choice {
        if let Some(a) = f.advice {
            return Choice::Resume(Resume {
                request: a.request,
                sample: f.observation.map_or(1, |o| o.sample),
            });
        }
        f.ask(id("inspect"), 30).unwrap_or(Choice::Finish)
    }
}

#[test]
fn returned_ask_clears_pending_and_wait_requires_post_advice_measurement() {
    let (p, key, grant) = setup("arm");
    let mut memory = Memory::default();
    let mut r = Resource::bind(p, &mut memory).unwrap();
    r.receive(0, Role::Issuer, key, &Event::Delegate(grant))
        .unwrap();
    r.receive(1, Role::Observer, key, &sample(p, 1, 1)).unwrap();
    r.receive(2, Role::Provider, key, &propose(10)).unwrap();
    assert!(r.pending().is_some());
    let mut skill = AskingSkill { skill: p.skill };
    r.step(3, key, &mut skill).unwrap();
    assert!(r.pending().is_none());
    assert_eq!(r.status().phase, Phase::Waiting);
    assert_eq!(r.help().unwrap().request.request, 1);
    assert_eq!(r.step(4, key, &mut skill), Err(Error::WrongPhase));
    assert_eq!(
        r.receive(4, Role::Writer, key, &Event::Commit(1)),
        Err(Error::WrongPhase)
    );
    let a = Advice {
        request: 1,
        context: p.context,
        goal: grant.goal,
        hint: id("inspect"),
    };
    r.receive(5, Role::Advisor, key, &Event::Advise(a)).unwrap();
    assert_eq!(r.status().phase, Phase::Review);
    assert_eq!(r.step(6, key, &mut skill), Err(Error::Reobserve));
    r.receive(6, Role::Observer, key, &sample(p, 2, 6)).unwrap();
    r.step(7, key, &mut skill).unwrap();
    assert_eq!(r.status().phase, Phase::Running);
    assert!(r.pending().is_none());
    r.step(8, key, &mut skill).unwrap();
    assert_eq!(r.help().unwrap().request.request, 2);
    r.tick(30).unwrap();
    assert_ne!(r.status().phase, Phase::Waiting);
    assert!(memory.writes.is_empty());
    assert_eq!(
        memory
            .stops
            .iter()
            .filter(|(_, phase, _)| *phase == Phase::Waiting)
            .count(),
        2
    );
}
