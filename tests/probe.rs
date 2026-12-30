//! Compiled as a native test and as standalone modules with no allocator.
#![cfg_attr(any(target_arch = "wasm32", target_os = "none"), no_std)]
#![cfg_attr(target_os = "none", no_main)]
use core::cell::Cell;
use weftlark::*;
const WIDTH: usize = 32;

#[cfg(target_arch = "wasm32")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    core::arch::wasm32::unreachable()
}
#[cfg(target_os = "none")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    // A probe that fails to return also fails the emulator's instruction bound.
    loop {
        core::hint::spin_loop();
    }
}

mod common;
#[path = "../examples/codex_lab/replay.rs"]
mod slides;
#[cfg(any(target_arch = "wasm32", target_os = "none"))]
#[path = "usage.rs"]
mod use_boundary;
use common::{id, setup};

#[derive(Default)]
struct Trace {
    writes: Cell<u32>,
    stops: Cell<u32>,
}
struct Device<'a> {
    trace: &'a Trace,
    accept: bool,
}
impl<S: Storage> Platform<S> for Device<'_> {
    fn try_write(&mut self, w: Write<S>) -> bool {
        if !self.accept {
            return false;
        }
        assert_eq!(w.values.as_slice(), &[10]);
        self.trace.writes.set(self.trace.writes.get() + 1);
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {
        self.trace.stops.set(self.trace.stops.get() + 1)
    }
}
#[inline(never)]
fn scenario(mode: i32) -> i32 {
    let log = Trace::default();
    let (p, k, g) = common::dimensions::<Inline<1>>(id("base"), 1, 1).unwrap();
    let mut lane = Resource::bind(
        p,
        Device {
            trace: &log,
            accept: mode != 2,
        },
    )
    .unwrap();
    let mut send = |now, event: Event<Inline<1>>| lane.receive(now, event.role(), k, &event);
    send(0, Event::Delegate(g)).unwrap();
    send(
        1,
        Event::Observe(Observe {
            stamp: Stamp {
                clock: p.clock,
                context: p.context,
                sampled_ns: 1,
                error_ns: 0,
            },
            sample: 1,
            clear: true,
            values: Values::from_slice(&[0]).unwrap(),
        }),
    )
    .unwrap();
    send(
        2,
        Event::Propose(Proposal {
            seq: 1,
            sample: 1,
            expires_ns: 10,
            values: Values::from_slice(&[10]).unwrap(),
        }),
    )
    .unwrap();
    match mode {
        0 => {
            assert!(send(3, Event::Commit(1)).unwrap().is_some());
            assert_eq!(send(3, Event::Commit(1)), Err(Error::NoCandidate));
            send(4, Event::Ack(1)).unwrap();
            send(5, Event::Revoke).unwrap();
        }
        1 => {
            send(3, Event::Revoke).unwrap();
            assert_eq!(send(3, Event::Commit(1)), Err(Error::WrongPhase));
        }
        2 => {
            assert_eq!(send(3, Event::Commit(1)), Err(Error::WriteFailed));
            assert_eq!(send(4, Event::Commit(1)), Err(Error::WrongPhase));
        }
        _ => return -1,
    }
    assert_eq!(log.stops.get(), 1);
    log.writes.get() as i32
}

#[inline(never)]
fn schedule() {
    let log = Trace::default();
    let dev = || Device {
        trace: &log,
        accept: true,
    };
    let mut reg = Registry::<_, 3, (), Inline<1>>::default();
    for (name, due) in [("arm", 70), ("base", 40), ("hand", 40)] {
        let (p, k, g) = common::dimensions::<Inline<1>>(id(name), 1, 1).unwrap();
        let idx = reg.register(p, dev()).unwrap();
        if name == "arm" {
            assert_eq!(reg.register(p, dev()), Err(Error::Duplicate));
            assert_eq!(
                reg.register(
                    Profile {
                        clock: id("foreign"),
                        resource: id("other"),
                        ..p
                    },
                    dev()
                ),
                Err(Error::ClockMismatch)
            );
        }
        let lane = reg.lane(idx).unwrap();
        lane.receive(1, Role::Issuer, k, &Event::Delegate(g))
            .unwrap();
        lane.receive(
            2,
            Role::Provider,
            k,
            &Event::Ask(Ask {
                request: 1,
                reason: id("inspect"),
                until_ns: due,
            }),
        )
        .unwrap();
    }
    assert_eq!(
        reg.select::<1>(3).unwrap()[0].unwrap().key.resource,
        id("base")
    );
    let pair = reg.select::<2>(4).unwrap();
    assert_eq!(pair[0].unwrap().key.resource, id("base"));
    assert_eq!(pair[1].unwrap().key.resource, id("hand"));
    let urgent = reg
        .select_by::<1>(5, |a, b| {
            a.key.resource == id("arm") && b.key.resource != id("arm")
        })
        .unwrap();
    assert_eq!(urgent[0].unwrap().key.resource, id("arm"));
    let remaining = reg.select::<3>(40).unwrap();
    assert_eq!(remaining[0].unwrap().key.resource, id("arm"));
    assert!(remaining[1].is_none() && remaining[2].is_none());
    assert!(reg.select::<1>(70).unwrap()[0].is_none());
    assert_eq!(log.writes.get(), 0);
    assert_eq!(log.stops.get(), 6);
}
struct FullSkill(Skill);
impl LocalSkill for FullSkill {
    fn identity(&self) -> Skill {
        self.0
    }
    fn decide(&mut self, frame: Frame<'_>) -> Choice {
        let obs = frame.observation.unwrap();
        Choice::Propose(Proposal {
            seq: frame.last_seq + 1,
            sample: obs.sample,
            expires_ns: frame.now + 7,
            values: obs.values,
        })
    }
}
#[derive(Default)]
struct Count {
    commits: u32,
    events: u32,
}
impl Audit for Count {
    fn record(
        &mut self,
        input: Input,
        event: &Event,
        status: Status,
        result: &Check<Option<Write>>,
    ) {
        self.events += 1;
        assert_eq!(event.role(), input.by);
        assert_eq!(status.phase, Phase::Running);
        if let Some(w) = result.unwrap() {
            assert_eq!(*event, Event::Commit(w.seq));
            assert_eq!(w.starts_ns, input.at_ns);
            self.commits += 1;
        }
    }
}
struct FullDevice(u32);
impl Platform for FullDevice {
    fn try_write(&mut self, w: Write) -> bool {
        self.0 += 1;
        w.values.as_slice() == [self.0 as i32 % 2; WIDTH]
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {
        panic!()
    }
}
#[inline(never)]
fn full_width() -> i32 {
    let (mut p, k, mut grant) = setup("arm");
    let mut axes = [p.axes.as_slice()[0]; WIDTH];
    let tokens = "abcdefghijklmnopqrstuvwxyz012345";
    for (i, a) in axes.iter_mut().enumerate() {
        a.name = id(&tokens[i..i + 1]);
    }
    p.axes = Axes::from_slice(&axes).unwrap();
    p.inputs = Axes::collect(axes.iter().map(|a| Signal {
        name: a.name,
        unit: a.unit,
    }))
    .unwrap();
    grant.lower = Values::from_slice(&[-50; WIDTH]).unwrap();
    grant.upper = Values::from_slice(&[50; WIDTH]).unwrap();
    grant.deadline_ns = 1_000;
    let mut count = Count::default();
    let mut device = FullDevice(0);
    let mut gate = Resource::bind_with_audit(p, &mut device, &mut count).unwrap();
    let mut skill = FullSkill(p.skill);
    gate.receive(0, Role::Issuer, k, &Event::Delegate(grant))
        .unwrap();
    for sample in 1..=64 {
        let now = u64::from(sample) * 5;
        let obs = Observe {
            stamp: Stamp {
                clock: p.clock,
                context: p.context,
                sampled_ns: now,
                error_ns: 0,
            },
            sample,
            clear: true,
            values: Values::from_slice(&[sample as i32 % 2; WIDTH]).unwrap(),
        };
        gate.receive(now, Role::Observer, k, &Event::Observe(obs))
            .unwrap();
        gate.step(now, k, &mut skill).unwrap();
        let seq = gate.pending().unwrap().seq;
        gate.receive(now + 1, Role::Writer, k, &Event::Commit(seq))
            .unwrap();
    }
    assert_eq!(count.events, 1 + 4 * 64);
    assert_eq!(count.commits, device.0);
    device.0 as i32
}
#[test]
fn full_width_with_audit() {
    assert_eq!(full_width(), 64);
}

type PairedHands = Inline<52, 1>;
struct Hands(i32);
impl Platform<PairedHands> for Hands {
    fn try_write(&mut self, w: Write<PairedHands>) -> bool {
        assert_eq!(self.0, 0);
        assert_eq!(w.values.len(), 52);
        assert_eq!(&w.values.as_slice()[..51], &[1; 51]);
        assert_eq!(w.values.as_slice()[51], 19);
        self.0 += w.values.len() as i32;
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {
        panic!()
    }
}

#[inline(never)]
fn one_to_many() -> i32 {
    let (p, k, g) = common::dimensions::<PairedHands>(id("hands"), 52, 1).unwrap();
    let mut hands = Hands(0);
    let mut gate = Resource::bind(p, &mut hands).unwrap();
    let mut deliver = |now, e: Event<PairedHands>| gate.receive(now, e.role(), k, &e);
    deliver(0, Event::Delegate(g)).unwrap();
    deliver(
        1,
        Event::Observe(Observe {
            stamp: Stamp {
                clock: p.clock,
                context: p.context,
                sampled_ns: 1,
                error_ns: 0,
            },
            sample: 1,
            clear: true,
            values: Values::from_slice(&[1]).unwrap(),
        }),
    )
    .unwrap();
    let submit = |tail| {
        let mut v = [1; 52];
        v[51] = tail;
        Event::Propose(Proposal {
            seq: 1,
            sample: 1,
            expires_ns: 10,
            values: Values::from_slice(&v).unwrap(),
        })
    };
    assert_eq!(deliver(2, submit(51)), Err(Error::OutOfScope));
    assert_eq!(deliver(2, submit(21)), Err(Error::StepLimit));
    assert_eq!(deliver(2, Event::Commit(1)), Err(Error::NoCandidate));
    deliver(2, submit(19)).unwrap();
    deliver(3, Event::Commit(1)).unwrap();
    assert_eq!(deliver(3, Event::Commit(1)), Err(Error::NoCandidate));
    hands.0
}
#[test]
fn one_sensor_controls_two_hands_atomically() {
    assert_eq!(one_to_many(), 52);
}

#[inline(never)]
fn consultation() -> i32 {
    use transition::{Branch, Decision, Delay, Findings, Intent, Reply, Window};
    let (profile, key, grant) = common::dimensions::<Inline<1>>(id("cart"), 1, 1).unwrap();
    let log = Trace::default();
    let run = id("trial");
    let mut ep = Installation {
        scope: Scope::new(World::Simulation, run).unwrap(),
        profile,
        release_id: [1; 32],
        binding_id: [2; 32],
    }
    .open(Device {
        trace: &log,
        accept: true,
    })
    .unwrap();
    let route = |by, source| Route {
        binding_id: [2; 32],
        by,
        origin: Origin {
            world: World::Simulation,
            run,
            source,
        },
    };
    ep.deliver(
        route(Role::Issuer, Source::Local),
        key,
        &Event::Delegate(grant),
        || 0,
    )
    .unwrap();
    let intent = Intent {
        id: [3; 32],
        pin: [2; 32],
        run,
        key,
        clock: profile.clock,
        goal: grant.goal,
        source: id("hold"),
        target: id("move"),
        window: Window {
            opened_ns: 1,
            until_ns: 18,
            limit_ns: 20,
            deadline_ns: grant.deadline_ns,
            tick_ns: 2,
            ttl_ns: 10,
            review_ns: 4,
            transfer_ns: 6,
            recovery_ns: 7,
        },
    };
    let time = Cell::new(1);
    let mut g = intent.bind(&mut ep, || time.get()).unwrap();
    let facts = Findings {
        recovery: Grade::Pass,
        maintain: Grade::Pass,
        entry: Grade::Pass,
        path: Grade::Pass,
        release: Grade::Pass,
        evidence: [4; 32],
    };
    for (n, at) in [(1, 3), (2, 7)] {
        time.set(at);
        g.forward(
            route(Role::Observer, Source::Measurement),
            key,
            &Event::Observe(Observe {
                stamp: Stamp {
                    clock: profile.clock,
                    context: profile.context,
                    sampled_ns: at,
                    error_ns: 0,
                },
                sample: n,
                clear: true,
                values: Values::from_slice(&[0]).unwrap(),
            }),
        )
        .unwrap();
        let reply = (n == 2).then_some(Reply {
            intent: intent.id,
            arrived_ns: 6,
            recommend: true,
        });
        let branch = match g.preview(reply, Some((n, facts))).unwrap() {
            Decision::Keep(Delay::Pending) if n == 1 => Branch::Maintain,
            Decision::Offer if n == 2 => Branch::Transfer,
            _ => panic!(),
        };
        g.propose(
            branch,
            Proposal {
                seq: n,
                sample: n,
                expires_ns: 16,
                values: Values::from_slice(&[10]).unwrap(),
            },
        )
        .unwrap();
        assert!(g.commit(reply, Some((n, facts))).unwrap().1.is_some());
    }
    time.set(9);
    g.forward(
        route(Role::Observer, Source::Measurement),
        key,
        &Event::Observe(Observe {
            stamp: Stamp {
                clock: profile.clock,
                context: profile.context,
                sampled_ns: 9,
                error_ns: 0,
            },
            sample: 3,
            clear: true,
            values: Values::from_slice(&[0]).unwrap(),
        }),
    )
    .unwrap();
    assert_eq!(
        g.commit(None, Some((3, facts))),
        Ok((Decision::Admit, None))
    );
    assert_eq!(g.next_review(), None);
    drop(g);
    assert_eq!(log.stops.get(), 0);
    log.writes.get() as i32
}

#[test]
fn no_allocator_through_consultation() {
    assert_eq!(consultation(), 2);
}

fn compare_prediction() -> i32 {
    use residual::{Band, Frame, Receipt, Status, Window};
    let window = Window {
        issued_ns: 0,
        at_ns: 1,
        ends_ns: 2,
        from_ns: 2,
        through_ns: 3,
        until_ns: 4,
    };
    let p = core::hint::black_box([Band { low: -10, high: 10 }; 32]);
    let mut m = p;
    m[31] = core::hint::black_box(Band { low: 11, high: 14 });
    let f = Frame {
        sampled_ns: 2,
        error_ns: 0,
        ready_ns: 3,
        bands: Some(&m),
    };
    let receipt = Receipt { ack_ns: Some(1) };
    assert_eq!(
        window.assess(&p, Some(receipt), Some(f), 3),
        Ok(Status::Contradicted)
    );
    m.len() as i32
}

#[test]
fn no_allocator_through_prediction_check() {
    assert_eq!(compare_prediction(), 32);
}

#[inline(never)]
fn slide_memory(mode: i32) -> i32 {
    // SharpaWave-lab's reviewed selection 71a825f4, synthetic sensor inputs.
    // The executable contains neither the author's source nor a JSON parser.
    let table: slides::memory::Table = [
        [88, 86],
        [175, 170],
        [175, 173],
        [175, 170],
        [315, 246],
        [522, 450],
        [588, 584],
        [590, 581],
        [662, 602],
        [808, 701],
        [899, 845],
        [915, 914],
        [927, 912],
        [960, 926],
        [988, 958],
        [999, 989],
        [1000, 1000],
        [1000, 1000],
        [1000, 1000],
        [1000, 1000],
    ];
    let goal = [12000, -9000];
    let mut samples = [Some([0, 0]); 20];
    samples[17..].fill(Some(goal));
    if mode == 2 {
        samples[16] = Some(goal);
        samples[19] = Some([12_150, -9_000]);
        let player = slides::memory::Player::new(table, goal)
            .unwrap()
            .with_watch();
        let out = slides::drive(player, |i| Some(samples[i]), |w| w.seq <= 19).unwrap();
        assert_eq!(out.request, Some(id("last_projection")));
        return out.writes().len() as i32;
    }
    let missing = mode == 1;
    if missing {
        samples[4] = None;
    }
    let end = if missing { 5 } else { 20 };
    let out = slides::play(table, goal, &samples[..end]).unwrap();
    assert_eq!(out.writes()[0], [1060, -770]);
    if missing {
        assert_eq!(out.request, Some(id("no_state")));
    } else {
        assert_eq!(out.request, None);
        assert_eq!(out.writes()[19], goal);
    }
    out.writes().len() as i32
}

#[test]
fn slide_memory_without_allocator() {
    assert_eq!(slide_memory(0), 20);
    assert_eq!(slide_memory(1), 4);
    assert_eq!(slide_memory(2), 19);
}

// The standalone probe owns this single entry symbol. No unsafe calls in the library.
#[cfg(any(target_arch = "wasm32", target_os = "none"))]
#[unsafe(no_mangle)]
pub extern "C" fn probe(mode: i32) -> i32 {
    if mode == 11 {
        use_boundary::boundary()
    } else if (8..=10).contains(&mode) {
        slide_memory(mode - 8)
    } else if mode == 7 {
        compare_prediction()
    } else if mode == 6 {
        consultation()
    } else if mode == 5 {
        one_to_many()
    } else if mode == 4 {
        full_width()
    } else if mode == 3 {
        schedule();
        3
    } else {
        scenario(mode)
    }
}
#[test]
fn accept_once() {
    assert_eq!(scenario(0), 1)
}
#[test]
fn revoked_first() {
    assert_eq!(scenario(1), 0)
}
#[test]
fn write_rejected() {
    assert_eq!(scenario(2), 0)
}
#[test]
fn three_contenders() {
    schedule()
}
