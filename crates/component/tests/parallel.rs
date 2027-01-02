//! Receiver cases and offline progress checks with a single simulated writer.
use serde_json::Value;
use std::sync::mpsc::{Sender, channel, sync_channel};
use std::thread;
use std::time::{Duration, Instant};
use weftlark::*;
use weftlark_component::composition::{Contract, Entry, Node};
use weftlark_component::parallel::{
    Basis, Cancel, Completion, Job, Kind, Pool, Rejected, SubmitError, Ticket,
};

fn id(name: &str) -> Id {
    Id::new(name).unwrap()
}

fn job(kind: Kind, branch: &str) -> Job {
    Job {
        basis: Basis {
            world: World::Simulation,
            run: id("run-1"),
            binding: [1; 32],
            generation: 1,
        },
        kind,
        branch: id(branch),
        until_ns: 9,
    }
}

// Channels establish ordering. Wall time only bounds a broken implementation.
const TIMEOUT: Duration = Duration::from_secs(10);

fn hold<T: Send + 'static>(
    pool: &mut Pool<T>,
    start: u64,
    job: Job,
    work: impl FnOnce(Cancel) -> T + Send + 'static,
) -> (Ticket, Sender<()>) {
    let (entered, started) = channel();
    let (release, resume) = channel();
    let ticket = pool
        .submit(start, job, move |cancel| {
            entered.send(thread::current().id()).unwrap();
            resume.recv_timeout(TIMEOUT).unwrap();
            work(cancel)
        })
        .unwrap();
    assert_ne!(
        started.recv_timeout(TIMEOUT).unwrap(),
        thread::current().id()
    );
    (ticket, release)
}

fn take<T: Send + 'static>(pool: &mut Pool<T>, now: u64, basis: Basis) -> Completion<T> {
    let start = Instant::now();
    loop {
        if let Some(done) = pool.try_take(now, basis) {
            return done;
        }
        assert!(start.elapsed() < TIMEOUT, "no completion");
        thread::yield_now();
    }
}

#[test]
fn protocol_receiver_cases_preserve_the_original_ticket_and_job() {
    let cases: Vec<Value> =
        serde_json::from_str(include_str!("../../../protocol/guides/parallel-cases.json")).unwrap();
    assert_eq!(cases.len(), 10);
    for case in cases {
        let kind = match case["kind"].as_str().unwrap() {
            "forecast" => Kind::Forecast,
            "sensor" => Kind::Sensor,
            other => panic!("unknown kind {other}"),
        };
        let work = Job {
            until_ns: case["until"].as_u64().unwrap(),
            ..job(kind, case["id"].as_str().unwrap())
        };
        let mut pool = Pool::new(1).unwrap();
        let start = case["start"].as_u64().unwrap();
        let now = case["now"].as_u64().unwrap();
        let (ticket, release) = hold(&mut pool, start, work, move |_| work.branch);
        let mut current = work.basis;
        match case["change"].as_str().unwrap() {
            "same" => {}
            "binding" => current.binding[31] ^= 1,
            "generation" => current.generation += 1,
            "run" => current.run = id("run-2"),
            "world" => current.world = World::Physical,
            "cancel" => assert!(pool.cancel(&ticket)),
            other => panic!("unknown change {other}"),
        }
        release.send(()).unwrap();
        let done = take(&mut pool, now, current);
        assert_eq!(done.ticket, ticket, "{case}");
        assert_eq!(done.job, work, "{case}");
        let result = match done.result {
            Ok(branch) => {
                assert_eq!(branch, work.branch);
                match done.job.kind {
                    Kind::Forecast => "forecast",
                    Kind::Sensor => "sensor",
                }
            }
            Err(Rejected::Obsolete) => "obsolete",
            Err(Rejected::Cancelled) => "cancelled",
            Err(Rejected::Clock) => "clock",
            Err(Rejected::Expired) => "expired",
            Err(Rejected::Panicked) => panic!("unexpected worker panic in {case}"),
        };
        assert_eq!(case["result"], result, "{case}");
        assert_eq!(pool.outstanding(), 0);
        assert!(pool.try_take(now, current).is_none());
        assert!(!pool.cancel(&ticket));
    }
}

#[test]
fn invalid_work_never_occupies_a_slot() {
    assert!(Pool::<()>::new(0).is_err());
    let mut pool = Pool::new(1).unwrap();
    let mut work = job(Kind::Forecast, "turn");
    for until_ns in [2, 3, MAX_TIME + 1] {
        let bad = Job { until_ns, ..work };
        assert_eq!(pool.submit(3, bad, |_| ()), Err(SubmitError::Invalid));
    }
    work.branch = Id::default();
    assert_eq!(pool.submit(3, work, |_| ()), Err(SubmitError::Invalid));
    work.branch = id("turn");
    work.basis.run = Id::default();
    assert_eq!(pool.submit(3, work, |_| ()), Err(SubmitError::Invalid));
    work.basis.run = id("run-1");
    work.basis.generation = 0;
    assert_eq!(pool.submit(3, work, |_| ()), Err(SubmitError::Invalid));
    assert_eq!(pool.outstanding(), 0);
}

#[test]
fn rollback_without_a_reply_invalidates_all_pending_branches() {
    let mut pool = Pool::new(2).unwrap();
    let a = job(Kind::Forecast, "a");
    let b = job(Kind::Forecast, "b");
    let (first, resume_a) = hold(&mut pool, 2, a, |_| 1);
    let (second, resume_b) = hold(&mut pool, 3, b, |_| 2);
    assert!(pool.try_take(5, a.basis).is_none());
    // Both starts precede 4. A check against submission time alone would pass.
    assert!(pool.try_take(4, a.basis).is_none());
    assert_eq!(pool.outstanding(), 2);
    for (ticket, resume) in [(second, resume_b), (first, resume_a)] {
        resume.send(()).unwrap();
        let done = take(&mut pool, 6, a.basis);
        assert_eq!(done.ticket, ticket);
        assert_eq!(done.result, Err(Rejected::Clock));
    }
    let mut fresh = a;
    fresh.basis.generation += 1;
    pool.submit(7, fresh, |_| 3).unwrap();
    assert_eq!(take(&mut pool, 7, fresh.basis).result, Ok(3));
}

#[test]
fn cancellation_holds_capacity_and_never_follows_a_ticket_into_another_slot() {
    let work = job(Kind::Sensor, "left");
    let mut pool = Pool::new(1).unwrap();
    let mut other = Pool::new(1).unwrap();
    let (report, observed) = channel();
    let (old, release) = hold(&mut pool, 3, work, move |cancel| {
        report.send(cancel.cancelled()).unwrap();
        1
    });
    let (foreign, finish) = hold(&mut other, 3, work, |_| 2);
    assert_ne!(old, foreign);
    assert!(!other.cancel(&old));
    assert!(!pool.cancel(&foreign));
    assert!(pool.cancel(&old.clone()));
    assert!(!pool.cancel(&old));
    assert!(pool.try_take(4, work.basis).is_none());
    assert_eq!(pool.outstanding(), 1);
    assert_eq!(pool.submit(4, work, |_| 3), Err(SubmitError::Full));
    finish.send(()).unwrap();
    assert_eq!(take(&mut other, 4, work.basis).result, Ok(2));
    release.send(()).unwrap();
    assert!(observed.recv_timeout(TIMEOUT).unwrap());
    assert_eq!(
        take(&mut pool, 5, work.basis).result,
        Err(Rejected::Cancelled)
    );

    let (next, finish) = hold(&mut pool, 6, work, |_| 3);
    assert_ne!(old, next);
    assert!(!pool.cancel(&old));
    finish.send(()).unwrap();
    let done = take(&mut pool, 7, work.basis);
    assert_eq!(done.ticket, next);
    assert_eq!(done.result, Ok(3));
}

#[test]
fn cancellation_precedes_worker_panic_and_panic_precedes_expiry() {
    let work = job(Kind::Forecast, "fault");
    let mut pool = Pool::<()>::new(2).unwrap();
    let (first, resume_a) = hold(&mut pool, 3, work, |_| panic!("cancelled worker"));
    let (second, resume_b) = hold(&mut pool, 3, work, |_| panic!("late worker"));
    // Both closures are already running, so cancellation cannot skip the panic.
    assert!(pool.cancel(&first));
    for (ticket, resume, reason) in [
        (first, resume_a, Rejected::Cancelled),
        (second, resume_b, Rejected::Panicked),
    ] {
        resume.send(()).unwrap();
        let done = take(&mut pool, work.until_ns, work.basis);
        assert_eq!(done.ticket, ticket);
        assert_eq!(done.result, Err(reason));
    }
}

#[test]
fn panic_releases_only_its_own_slot_and_close_drains_the_rest() {
    let mut pool = Pool::new(2).unwrap();
    let work = job(Kind::Forecast, "slow");
    let (slow, release) = hold(&mut pool, 3, work, |_| 1);
    let failed = pool
        .submit(3, job(Kind::Forecast, "fault"), |_| panic!("worker fault"))
        .unwrap();
    let done = take(&mut pool, 4, work.basis);
    assert_eq!(done.ticket, failed);
    assert_eq!(done.result, Err(Rejected::Panicked));
    assert_eq!(pool.outstanding(), 1);
    pool.submit(4, job(Kind::Forecast, "retry"), |_| 2).unwrap();
    assert_eq!(take(&mut pool, 5, work.basis).result, Ok(2));
    pool.close();
    pool.close();
    assert_eq!(pool.submit(5, work, |_| 3), Err(SubmitError::Closed));
    assert_eq!(pool.outstanding(), 1);
    release.send(()).unwrap();
    let done = take(&mut pool, 6, work.basis);
    assert_eq!(done.ticket, slow);
    assert_eq!(done.result, Err(Rejected::Cancelled));
    assert_eq!(pool.outstanding(), 0);
    assert_eq!(pool.submit(7, work, |_| 4), Err(SubmitError::Closed));
}

#[derive(Default)]
struct Drive {
    writes: usize,
    stop: Option<(u64, Phase, Cause)>,
}

impl Platform for Drive {
    fn try_write(&mut self, _: Write) -> bool {
        self.writes += 1;
        true
    }

    fn barrier(&mut self, _: Key, now: u64, phase: Phase, cause: Cause) {
        self.stop = Some((now, phase, cause));
    }
}

fn running(device: &mut Drive, task: Id) -> (Resource<&mut Drive>, Event) {
    let profile = Profile {
        resource: id("slide"),
        profile: id("slide.1"),
        clock: id("sim"),
        frame: id("rail"),
        context: id("lab"),
        epoch: 1,
        floor: 0,
        skill: Skill {
            name: id("advance"),
            revision: id("1"),
            mode: id("position"),
            criterion: id("arrival"),
        },
        tick_ns: 1,
        ttl_ns: 6,
        axes: Axes::from_slice(&[Axis {
            name: id("x"),
            unit: id("mm"),
            min: 0,
            max: 20,
            max_step: 2,
            initial: 10,
        }])
        .unwrap(),
        inputs: Axes::from_slice(&[Signal {
            name: id("x"),
            unit: id("mm"),
        }])
        .unwrap(),
    };
    let key = Key {
        resource: profile.resource,
        task,
        generation: 1,
    };
    let grant = Grant {
        profile: profile.profile,
        epoch: profile.epoch,
        context: profile.context,
        skill: profile.skill,
        goal: id("end"),
        deadline_ns: 9,
        lower: Values::from_slice(&[0]).unwrap(),
        upper: Values::from_slice(&[20]).unwrap(),
    };
    let mut resource = Resource::bind(profile, device).unwrap();
    let delegate = Event::Delegate(grant);
    resource.receive(0, Role::Issuer, key, &delegate).unwrap();
    (resource, delegate)
}

fn sample(n: u32, x: i32) -> Observe {
    Observe {
        stamp: Stamp {
            clock: id("sim"),
            context: id("lab"),
            sampled_ns: n.into(),
            error_ns: 0,
        },
        sample: n,
        clear: true,
        values: Values::from_slice(&[x]).unwrap(),
    }
}

fn propose(seq: u32, sample: u32, target: i32) -> Event {
    Event::Propose(Proposal {
        seq,
        sample,
        expires_ns: 9,
        values: Values::from_slice(&[target]).unwrap(),
    })
}

#[test]
fn sibling_calls_share_one_writer_through_revocation() {
    let contract = |call, subject| Contract {
        call: [call; 32],
        subject: [subject; 32],
        until_ns: 9,
    };
    let calls = [contract(2, 2), contract(3, 2)];
    let mut parent = Node::new(Entry::root(contract(1, 1)).unwrap(), calls).unwrap();
    let children = calls.map(|c| Node::new(parent.issue(c.call, 0).unwrap(), []).unwrap());
    // The host has resolved both aliases to the same slide. Only its issuer
    // assigns generations, in receive order, whichever child arrives first.
    let [first, second] = thread::scope(|threads| {
        let (send, requests) = sync_channel(0);
        for (child, task) in children.iter().zip(["advance", "inspect"]) {
            let send = send.clone();
            threads.spawn(move || {
                assert!(!child.stopped());
                send.send(id(task)).unwrap();
            });
        }
        drop(send);
        std::array::from_fn(|_| requests.recv_timeout(TIMEOUT).unwrap())
    });
    let mut device = Drive::default();
    let (mut slide, delegate) = running(&mut device, first);
    let owner = slide.key();
    let rival = Key {
        task: second,
        generation: 2,
        ..owner
    };
    assert_eq!(
        slide.receive(0, Role::Issuer, rival, &delegate),
        Err(Error::Busy)
    );
    slide
        .receive(1, Role::Observer, owner, &Event::Observe(sample(1, 10)))
        .unwrap();
    slide
        .receive(2, Role::Provider, owner, &propose(1, 1, 11))
        .unwrap();
    let copied = Key {
        task: second,
        ..owner
    };
    assert_eq!(
        slide.receive(2, Role::Writer, copied, &Event::Commit(1)),
        Err(Error::WrongTask)
    );
    slide
        .receive(2, Role::Writer, owner, &Event::Commit(1))
        .unwrap()
        .unwrap();
    slide
        .receive(3, Role::Provider, owner, &propose(2, 1, 12))
        .unwrap();

    parent.stop();
    assert!(children.iter().all(Node::stopped));
    // Closing admission and revoking the actual grant are separate steps.
    slide
        .receive(4, Role::Issuer, owner, &Event::Revoke)
        .unwrap();
    assert_eq!(
        slide.receive(5, Role::Writer, owner, &Event::Commit(2)),
        Err(Error::WrongPhase)
    );
    assert_eq!(
        slide.receive(5, Role::Issuer, rival, &delegate),
        Err(Error::Busy)
    );
    assert!(!parent.state().released);
    assert_eq!(device.writes, 1);
    assert_eq!(device.stop, Some((4, Phase::Retiring, Cause::Revoked)));
}

#[test]
fn sensor_and_writer_advance_while_both_forecasts_are_busy() {
    let mut device = Drive::default();
    let (mut slide, _) = running(&mut device, id("move"));
    let key = slide.key();
    let first = sample(1, 10);
    slide
        .receive(1, Role::Observer, key, &Event::Observe(first))
        .unwrap();

    let mut forecasts = Pool::new(2).unwrap();
    let mut sensors = Pool::new(1).unwrap();
    let left = job(Kind::Forecast, "left");
    let right = job(Kind::Forecast, "right");
    let mut camera = job(Kind::Sensor, "camera");
    camera.basis.binding = [2; 32];
    let x = first.values.as_slice()[0];
    let (slow, resume_left) = hold(&mut forecasts, 2, left, move |_| x - 2);
    let (fast, resume_right) = hold(&mut forecasts, 2, right, move |_| x + 2);
    assert_eq!(
        forecasts.submit(2, left, move |_| x),
        Err(SubmitError::Full)
    );
    let frame = 10_i32.to_le_bytes();
    let (read, decode) = hold(&mut sensors, 2, camera, move |_| {
        sample(2, i32::from_le_bytes(frame))
    });

    // All three workers are still held. Only the writer can consume the proposal.
    slide
        .receive(3, Role::Provider, key, &propose(1, 1, 11))
        .unwrap();
    assert_eq!(
        slide.receive(3, Role::Advisor, key, &Event::Commit(1)),
        Err(Error::WrongRole)
    );
    let write = slide
        .receive(3, Role::Writer, key, &Event::Commit(1))
        .unwrap()
        .unwrap();
    assert_eq!((write.starts_ns, write.ends_ns), (3, 4));
    decode.send(()).unwrap();
    let decoded = take(&mut sensors, 4, camera.basis);
    assert_eq!(decoded.ticket, read);
    let measurement = Event::Observe(decoded.result.unwrap());
    let scope = Scope::new(camera.basis.world, camera.basis.run).unwrap();
    let source = |source| Origin {
        world: scope.world(),
        run: scope.run(),
        source,
    };
    scope
        .check(source(Source::Measurement), &measurement)
        .unwrap();
    slide.receive(4, Role::Observer, key, &measurement).unwrap();
    slide
        .receive(4, Role::Provider, key, &propose(2, 2, 12))
        .unwrap();
    assert_eq!(slide.pending_window().unwrap().sample_until_ns, 8);
    let write = slide
        .receive(5, Role::Writer, key, &Event::Commit(2))
        .unwrap()
        .unwrap();
    assert_eq!(write.values.as_slice(), &[12]);

    resume_right.send(()).unwrap();
    let done = take(&mut forecasts, 6, right.basis);
    assert_eq!(done.ticket, fast);
    assert_eq!(done.result, Ok(12));
    let predicted = Event::Observe(sample(3, done.result.unwrap()));
    assert_eq!(
        scope.check(source(Source::Forecast), &predicted),
        Err(Error::WrongSource)
    );
    slide
        .receive(6, Role::Provider, key, &propose(3, 2, 13))
        .unwrap();
    // The command would end at sample time 2 + TTL 6, despite decoding at 4.
    assert_eq!(
        slide.receive(7, Role::Writer, key, &Event::Commit(3)),
        Err(Error::StaleSample)
    );
    assert!(forecasts.try_take(9, left.basis).is_none());
    assert_eq!(forecasts.outstanding(), 1);
    slide.tick(9).unwrap();
    assert_eq!(slide.status().outcome, Outcome::Unknown);
    assert_eq!(device.writes, 2);
    assert_eq!(device.stop, Some((9, Phase::Retiring, Cause::Expired)));
    resume_left.send(()).unwrap();
    let late = take(&mut forecasts, 9, left.basis);
    assert_eq!(late.ticket, slow);
    assert_eq!(late.result, Err(Rejected::Expired));
}
