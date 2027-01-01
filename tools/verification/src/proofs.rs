use weftlark::*;

type One = Inline<1, 0>;
type Gate<'a> = Resource<&'a mut Sink, (), One>;

#[derive(Default)]
struct Sink {
    writes: u32,
    last: Option<Write<One>>,
}

impl Platform<One> for Sink {
    fn try_write(&mut self, command: Write<One>) -> bool {
        self.writes += 1;
        self.last = Some(command);
        true
    }

    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

fn start(
    sink: &mut Sink,
    tick_ns: u64,
    ttl_ns: u64,
    deadline_ns: u64,
    initial: i32,
    max_step: i32,
    generation: u32,
) -> (Gate<'_>, Key, Grant<One>) {
    let id = Id::handle(1);
    let skill = Skill {
        name: id,
        revision: id,
        mode: id,
        criterion: id,
    };
    let axis = Axis {
        name: id,
        unit: id,
        min: i32::MIN,
        max: i32::MAX,
        initial,
        max_step,
    };
    let profile = Profile::<One> {
        resource: id,
        profile: id,
        clock: id,
        frame: id,
        context: id,
        epoch: 1,
        floor: 0,
        tick_ns,
        ttl_ns,
        skill,
        axes: Axes::from_slice(&[axis]).unwrap(),
        inputs: Axes::default(),
    };
    let key = Key {
        resource: id,
        task: id,
        generation,
    };
    let grant = Grant::<One> {
        profile: id,
        epoch: 1,
        context: id,
        skill,
        goal: id,
        deadline_ns,
        lower: Values::from_slice(&[i32::MIN]).unwrap(),
        upper: Values::from_slice(&[i32::MAX]).unwrap(),
    };
    let mut r = Resource::bind(profile, sink).unwrap();
    r.receive(0, Role::Issuer, key, &Event::Delegate(grant.clone()))
        .unwrap();
    (r, key, grant)
}

fn stamp(sampled_ns: u64, error_ns: u64) -> Stamp {
    Stamp {
        clock: Id::handle(1),
        context: Id::handle(1),
        sampled_ns,
        error_ns,
    }
}

fn propose(
    r: &mut Gate<'_>,
    key: Key,
    at: u64,
    observation: Stamp,
    clear: bool,
    expires_ns: u64,
    value: i32,
) -> Check<Option<Write<One>>> {
    let obs = Observe {
        stamp: observation,
        sample: 1,
        clear,
        values: Axes::default(),
    };
    r.receive(at, Role::Observer, key, &Event::Observe(obs))?;
    let p = Proposal {
        seq: 1,
        sample: 1,
        expires_ns,
        values: Values::from_slice(&[value]).unwrap(),
    };
    r.receive(at, Role::Provider, key, &Event::Propose(p))
}

/// Compare the full-width implementation with a wider mathematical oracle.
/// No assumption that the observation or proposal will be accepted.
#[kani::proof]
#[kani::unwind(7)]
fn commit_window() {
    let (tick, ttl, deadline, expires): (u64, u64, u64, u64) = kani::any();
    let (at, now, sample, error): (u64, u64, u64, u64) = kani::any();
    let (initial, step, value): (i32, i32, i32) = kani::any();
    let clear: bool = kani::any();
    kani::assume(0 < tick && tick < ttl && ttl <= MAX_TIME);
    kani::assume(tick < deadline && deadline <= MAX_TIME && expires <= MAX_TIME);
    kani::assume(at <= now && now <= MAX_TIME && sample <= MAX_TIME && error <= MAX_TIME);
    kani::assume(step > 0);

    let allowed = |time: u64| {
        let end = i128::from(time) + i128::from(tick);
        let lower = i128::from(sample) - i128::from(error);
        lower >= 0
            && i128::from(sample) + i128::from(error) <= i128::from(at)
            && clear
            && end < i128::from(expires)
            && expires <= deadline
            && end < lower + i128::from(ttl)
            && (i64::from(value) - i64::from(initial)).abs() <= i64::from(step)
    };
    let mut sink = Sink::default();
    let (mut r, key, _) = start(&mut sink, tick, ttl, deadline, initial, step, 1);
    let proposed = propose(&mut r, key, at, stamp(sample, error), clear, expires, value);
    assert_eq!(proposed.is_ok(), allowed(at));
    let reply = r.receive(now, Role::Writer, key, &Event::Commit(1));
    let sent = allowed(at) && allowed(now);
    assert_eq!(reply.is_ok(), sent);
    let receipt = reply.ok().flatten();
    assert_eq!(receipt.is_some(), sent);
    kani::cover!(sent, "a write is possible");
    kani::cover!(allowed(at) && !sent, "a valid proposal can expire");
    if let Some(w) = &receipt {
        assert_eq!(w.key, key);
        assert_eq!(w.seq, 1);
        assert_eq!(w.starts_ns, now);
        assert_eq!(w.ends_ns, now + tick);
        assert_eq!(w.values.as_slice(), &[value]);
        assert!(r.pending().is_none());
        // The overlap guard alone cannot protect this retry at the exact end.
        assert!(
            r.receive(w.ends_ns, Role::Writer, key, &Event::Commit(1))
                .is_err()
        );
    }
    assert_eq!(sink.writes, u32::from(sent));
    assert_eq!(sink.last, receipt);
}

/// Reusing the same task and sequence must not revive the previous key.
/// The next grant may be refused, including when u32::MAX was consumed.
#[kani::proof]
#[kani::unwind(7)]
fn barrier_and_regrant() {
    let (old, new): (u32, u32) = kani::any();
    kani::assume(old != 0 && new != 0);
    let mut sink = Sink::default();
    let (mut r, key, grant) = start(&mut sink, 2, 10, 20, 0, 1, old);
    propose(&mut r, key, 1, stamp(1, 0), true, 20, 1).unwrap();
    assert!(r.receive(1, Role::Advisor, key, &Event::Commit(1)).is_err());
    assert!(r.pending().is_some());
    if kani::any() {
        r.receive(1, Role::Issuer, key, &Event::Revoke).unwrap();
    } else {
        r.receive(1, Role::Platform, key, &Event::Veto(true))
            .unwrap();
        r.receive(1, Role::Platform, key, &Event::Veto(false))
            .unwrap();
    }
    assert_eq!(r.status().phase, Phase::Retiring);
    assert!(r.pending().is_none());
    assert!(r.receive(1, Role::Writer, key, &Event::Commit(1)).is_err());
    let next = Key {
        generation: new,
        ..key
    };
    assert!(
        r.receive(1, Role::Issuer, next, &Event::Delegate(grant.clone()))
            .is_err()
    );
    let proof = Effect {
        stamp: stamp(1, 0),
        proof: 1,
        exited: true,
    };
    r.receive(1, Role::Observer, key, &Event::Effect(proof))
        .unwrap();
    r.receive(1, Role::Platform, key, &Event::Exit(1)).unwrap();
    let accepted = r.receive(1, Role::Issuer, next, &Event::Delegate(grant));
    assert_eq!(accepted.is_ok(), new > old);
    kani::cover!(old == u32::MAX, "the last generation has no successor");
    kani::cover!(accepted.is_ok(), "a newer grant may write");
    if new > old {
        propose(&mut r, next, 1, stamp(1, 0), true, 20, 1).unwrap();
        assert_eq!(
            r.receive(1, Role::Writer, key, &Event::Commit(1)),
            Err(Error::WrongGeneration)
        );
        assert!(
            r.receive(1, Role::Writer, next, &Event::Commit(1))
                .unwrap()
                .is_some()
        );
    }
    assert_eq!(sink.writes, u32::from(new > old));
    assert_eq!(sink.last.map(|w| w.key), (new > old).then_some(next));
}

fn grade() -> Grade {
    match kani::any::<u8>() {
        0 => Grade::Fail,
        1 => Grade::Pass,
        _ => Grade::Unknown,
    }
}

/// At equal delivery times, the order relative to the latest barrier matters.
/// The result can be decided before or after exit. A violation still wins.
#[kani::proof]
#[kani::unwind(7)]
fn evidence_and_exit() {
    let (before, exited, refresh, violated): (bool, bool, bool, bool) = kani::any();
    let (target, constraints, history) = (grade(), grade(), grade());
    let mut sink = Sink::default();
    let (mut r, key, _) = start(&mut sink, 2, 10, 20, 0, 1, 1);
    propose(&mut r, key, 1, stamp(1, 0), true, 20, 1).unwrap();
    r.receive(1, Role::Writer, key, &Event::Commit(1)).unwrap();
    r.receive(3, Role::Device, key, &Event::Ack(1)).unwrap();
    assert_eq!(r.status().outcome, Outcome::Unknown);
    let e = Event::Effect(Effect {
        stamp: stamp(3, 0),
        proof: 1,
        exited,
    });
    if before {
        r.receive(3, Role::Observer, key, &e).unwrap();
    }
    r.receive(3, Role::Provider, key, &Event::Finish).unwrap();
    if !before {
        r.receive(3, Role::Observer, key, &e).unwrap();
    }
    if refresh {
        r.receive(3, Role::Platform, key, &Event::Veto(true))
            .unwrap();
    }
    let final_proof = !before && !refresh;
    assert_eq!(r.status().cause, Cause::Finished);
    let closed = r.receive(3, Role::Platform, key, &Event::Exit(1)).is_ok();
    assert_eq!(closed, final_proof && exited);
    let phase = if closed {
        Phase::Closed
    } else {
        Phase::Retiring
    };
    assert_eq!(r.status().phase, phase);
    assert_eq!(r.status().outcome, Outcome::Unknown);
    if violated {
        r.receive(3, Role::Verifier, key, &Event::Violation(1))
            .unwrap();
    }
    let assessment = Assessment {
        proof: 1,
        criterion: Id::handle(1),
        goal: Id::handle(1),
        target,
        constraints,
        history,
    };
    let judged = r
        .receive(3, Role::Verifier, key, &Event::Verify(assessment))
        .is_ok();
    assert_eq!(judged, final_proof);
    let expected = match (target, constraints, history) {
        _ if violated => Outcome::Failure,
        _ if !final_proof => Outcome::Unknown,
        (Grade::Pass, Grade::Pass, Grade::Pass) => Outcome::Success,
        (Grade::Fail, _, _) | (_, Grade::Fail, _) | (_, _, Grade::Fail) => Outcome::Failure,
        _ => Outcome::Unknown,
    };
    assert_eq!(r.status().phase, phase);
    assert_eq!(r.status().outcome, expected);
    kani::cover!(
        !closed && expected == Outcome::Success,
        "success without exit"
    );
    kani::cover!(
        closed && expected == Outcome::Unknown,
        "exit without success"
    );
    r.receive(3, Role::Verifier, key, &Event::Violation(1))
        .unwrap();
    assert_eq!(r.status().phase, phase);
    assert_eq!(r.status().outcome, Outcome::Failure);
    assert_eq!(sink.writes, 1);
}

/// A reply cannot revive a pre-help proposal. Even a newer nominal sample
/// may straddle the advice time when the clock error is taken into account.
#[kani::proof]
#[kani::unwind(7)]
fn help_and_review() {
    let (sample, error, now): (u64, u64, u64) = kani::any();
    let clear: bool = kani::any();
    kani::assume(2 <= sample && sample <= MAX_TIME && error <= sample);
    kani::assume(sample + error <= now && now <= MAX_TIME);
    let mut sink = Sink::default();
    let (mut r, key, _) = start(&mut sink, 2, 10, 24, 0, 1, 1);
    propose(&mut r, key, 1, stamp(1, 0), true, 24, 1).unwrap();
    let id = Id::handle(1);
    let ask = Ask {
        request: 1,
        reason: id,
        until_ns: 20,
    };
    r.receive(1, Role::Provider, key, &Event::Ask(ask)).unwrap();
    assert!(r.pending().is_none());
    let answer = Advice {
        request: 1,
        context: id,
        goal: id,
        hint: id,
    };
    r.receive(2, Role::Advisor, key, &Event::Advise(answer))
        .unwrap();
    assert_eq!(r.status().phase, Phase::Review);
    assert!(r.receive(2, Role::Writer, key, &Event::Commit(1)).is_err());

    let obs = Observe {
        stamp: stamp(sample, error),
        sample: 2,
        clear,
        values: Axes::default(),
    };
    let arrived = r.receive(now, Role::Observer, key, &Event::Observe(obs));
    assert_eq!(arrived.is_ok(), now < 20);
    let resume = Resume {
        request: 1,
        sample: 2,
    };
    let resumed = r.receive(now, Role::Provider, key, &Event::Resume(resume));
    let lower = i128::from(sample) - i128::from(error);
    let allowed = now < 20 && lower > 2 && clear && i128::from(now) < lower + 10;
    assert_eq!(resumed.is_ok(), allowed);
    assert_eq!(
        r.status().phase,
        if now >= 20 {
            Phase::Retiring
        } else if allowed {
            Phase::Running
        } else {
            Phase::Review
        }
    );
    assert!(
        r.receive(now, Role::Writer, key, &Event::Commit(1))
            .is_err()
    );
    assert_eq!(sink.writes, 0);
    kani::cover!(allowed, "a new observation permits recovery");
    kani::cover!(
        now < 10 && sample > 2 && lower == 2 && clear,
        "nominal time after advice, earliest time equal"
    );
}
