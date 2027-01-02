//! Exercise the optional verifier against the actual resource gate. All
//! inputs are synthetic. A rail pulse delivers a tray of two named items.
use weftlark::*;
use weftlark_supervision::*;

struct Sim;
impl Platform for Sim {
    fn try_write(&mut self, _: Write) -> bool {
        true
    }
    fn barrier(&mut self, _: Key, _: u64, _: Phase, _: Cause) {}
}

fn id(s: &str) -> Id {
    Id::new(s).unwrap()
}

fn station(dispatch: bool) -> (Resource<Sim>, Claim) {
    let mut p = example_feedback::profile();
    p.tick_ns = 2;
    p.ttl_ns = 10;
    p.skill.criterion = id("seated.v1");
    let mut r = Resource::bind(p, Sim).unwrap();
    let key = Key {
        resource: p.resource,
        task: id("deliver"),
        generation: 1,
    };
    let goal = id("rack");
    let one = |v| Values::from_slice(&[v]).unwrap();
    let stamp = |sampled_ns, error_ns| Stamp {
        clock: p.clock,
        context: p.context,
        sampled_ns,
        error_ns,
    };
    let mut send = |now, event: Event| r.receive(now, event.role(), key, &event).unwrap();
    send(
        0,
        Event::Delegate(Grant {
            profile: p.profile,
            epoch: p.epoch,
            context: p.context,
            skill: p.skill,
            goal,
            deadline_ns: 100,
            lower: one(-10),
            upper: one(10),
        }),
    );
    if dispatch {
        send(
            1,
            Event::Observe(Observe {
                stamp: stamp(1, 0),
                sample: 1,
                clear: true,
                values: one(0),
            }),
        );
        send(
            1,
            Event::Propose(Proposal {
                seq: 1,
                sample: 1,
                expires_ns: 9,
                values: one(5),
            }),
        );
        assert!(send(1, Event::Commit(1)).is_some());
    }
    send(6, Event::Finish);
    let effect = Effect {
        stamp: stamp(17, 2),
        proof: 1,
        exited: false,
    };
    send(19, Event::Effect(effect));
    let c = Claim {
        run: id("sim"),
        key,
        goal,
        criterion: p.skill.criterion,
        subject: id("tray.v1"),
        quantity: id("seated"),
        unit: id("bool"),
        proof: effect.proof,
        stamp: effect.stamp,
    };
    (r, c)
}

fn record<T>(claim: Claim, value: T) -> Reading<'static, T> {
    Reading {
        claim,
        capture: id("station.frame"),
        sources: Sources {
            sensor: id("camera"),
            calibration: id("bench"),
            other_roots: Some(&[]),
        },
        value,
    }
}

fn readings(c: Claim) -> [Reading<'static, Finding>; 2] {
    ["a", "b"].map(|s| {
        record(
            c,
            Finding {
                subject: id(s),
                grade: Grade::Pass,
                until_ns: 21,
            },
        )
    })
}

fn inputs<'a>(findings: &'a [Reading<'a, Finding>]) -> Verification<'a> {
    Verification {
        control: example_feedback::control_source(),
        findings,
        inventory: None,
        constraints: Grade::Pass,
        history: Grade::Pass,
    }
}

#[test]
fn delay_regrades_and_new_proof_needs_its_own_findings() {
    let (mut r, c) = station(true);
    let roster = [id("a"), id("b")];
    let order = Completion::new(c, TargetScope::Named, &roster, 10).unwrap();
    let records = readings(c);
    let preview = order
        .review(20, example_feedback::control_source(), &records, None)
        .unwrap();
    assert_eq!(preview.target, Grade::Pass);
    // The base effect lasts until 25. The individual readings expire earlier.
    let report = order.verify(&mut r, 21, inputs(&records)).unwrap();
    assert_eq!((report.target, report.unknown), (Grade::Unknown, 2));
    assert_eq!(r.status().outcome, Outcome::Unknown);

    let effect = Effect {
        proof: 2,
        stamp: Stamp {
            sampled_ns: 22,
            error_ns: 0,
            ..c.stamp
        },
        exited: false,
    };
    r.receive(22, Role::Observer, c.key, &Event::Effect(effect))
        .unwrap();
    assert_eq!(
        order.verify(&mut r, 22, inputs(&records)),
        Err(CompletionError::WrongSnapshot)
    );
    let next = Claim {
        proof: 2,
        stamp: effect.stamp,
        ..c
    };
    let next_order = Completion::new(next, TargetScope::Named, &roster, 10).unwrap();
    let mut fresh = readings(next);
    for reading in &mut fresh {
        reading.value.until_ns = 30;
    }
    fresh[0].claim = c;
    assert_eq!(
        next_order
            .review(22, example_feedback::control_source(), &fresh, None)
            .unwrap()
            .unknown,
        1
    );
    fresh[0].claim = next;
    assert_eq!(
        next_order
            .verify(&mut r, 22, inputs(&fresh))
            .unwrap()
            .target,
        Grade::Pass
    );
    assert_eq!(
        (r.status().outcome, r.status().phase),
        (Outcome::Success, Phase::Retiring)
    );
}

#[test]
fn an_empty_survey_cannot_manufacture_a_dispatch() {
    let (mut r, c) = station(false);
    let order = Completion::new(c, TargetScope::Survey { allow_empty: true }, &[], 10).unwrap();
    let inventory = record(
        c,
        Inventory {
            subjects: &[],
            until_ns: 21,
        },
    );
    let check = Verification {
        inventory: Some(&inventory),
        ..inputs(&[])
    };
    assert_eq!(
        order.verify(&mut r, 20, check),
        Err(CompletionError::Gate(Error::NoDispatch))
    );
    assert_eq!(r.status().outcome, Outcome::Unknown);
}

#[test]
fn a_complete_target_cannot_erase_a_path_failure() {
    let (mut r, c) = station(true);
    let roster = [id("a"), id("b")];
    let order = Completion::new(c, TargetScope::Named, &roster, 10).unwrap();
    let records = readings(c);
    let check = Verification {
        history: Grade::Fail,
        ..inputs(&records)
    };
    assert_eq!(order.verify(&mut r, 20, check).unwrap().target, Grade::Pass);
    assert_eq!(r.status().outcome, Outcome::Failure);
}
