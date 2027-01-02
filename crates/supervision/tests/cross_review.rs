use weftlark::{Grade::*, Id};
use weftlark_supervision::cross_review::{Version::*, *};

fn id(name: &str) -> Id {
    Id::new(name).unwrap()
}

fn plan(starts: &[Id]) -> Plan<'_> {
    Plan {
        id: id("review"),
        split: Split::Holdout,
        starts,
        actions: [id("drive0"), id("drive1")],
        verifiers: [id("check0"), id("check1")],
    }
}

fn sample(start: Id) -> [Trial; 2] {
    let make = |name, run, truth, old, new| {
        let trace = Trace {
            plan: id("review"),
            split: Split::Holdout,
            start,
            action: id(name),
            run: id(run),
        };
        let decision = |name, verdict| Decision {
            trace,
            verifier: id(name),
            verdict,
        };
        Trial {
            trace,
            truth,
            decisions: [decision("check0", old), decision("check1", new)],
        }
    };
    [
        make("drive0", "r0", Fail, Pass, Unknown),
        make("drive1", "r1", Pass, Fail, Pass),
    ]
}

#[test]
fn distinguish_abstention_from_rejection_and_better_actions() {
    let starts = [id("a"), id("b"), id("c")];
    let a = sample(starts[0]);
    let mut b = sample(starts[1]);
    b[0].truth = Pass;
    b[1].truth = Fail;
    b[1].decisions[1].verdict = Fail;
    let mut c = sample(starts[2]);
    c[0].truth = Unknown;
    c[1].decisions[1].verdict = Unknown;
    let plan = plan(&starts);
    let r = plan.compare([a, b, c]).unwrap();
    assert_eq!(
        (r.plan(), r.split(), r.starts()),
        (plan.id, Split::Holdout, 3)
    );
    assert_eq!(r.actual(Fail, Pass), 1);
    assert_eq!(r.actual(Pass, Fail), 1);
    assert_eq!(r.actual(Unknown, Pass), 1);
    assert_eq!(r.decisions(Baseline, Fail, Pass, Unknown), 1);
    assert_eq!(r.decisions(Baseline, Fail, Pass, Fail), 0);
    assert_eq!(r.count(Baseline, Baseline, Fail, Pass), 1);
    assert_eq!(r.count(Baseline, Candidate, Fail, Pass), 0);
    assert_eq!(r.count(Candidate, Baseline, Pass, Fail), 2);
    assert_eq!(r.count(Candidate, Candidate, Pass, Pass), 1);
    let won = Outcome {
        truth: Pass,
        verdict: Pass,
    };
    let lost = Outcome {
        truth: Fail,
        verdict: Fail,
    };
    assert_eq!(r.transitions(won, lost), 1);
}

#[test]
fn require_exactly_the_planned_pairs() {
    let starts = [id("a"), id("b")];
    let [a, b] = starts.map(sample);
    let p = plan(&starts);
    assert_eq!(p.compare([a]), Err(Error::MissingPair(id("b"))));
    assert_eq!(p.compare([a, b, b]), Err(Error::ExtraPair));
    assert_eq!(p.compare([b, a]), Err(Error::WrongTrace(id("a"))));
    assert_eq!(p.compare([a, a]), Err(Error::WrongTrace(id("b"))));
    for bad in [
        &[][..],
        &[id("x"), id("x")],
        &[id("b"), id("a")],
        &[Id::default()],
    ] {
        assert_eq!(plan(bad).compare([a, b]), Err(Error::InvalidPlan));
    }
}

#[test]
fn reject_retagged_starts_and_old_judgments() {
    let starts = [id("a")];
    let p = plan(&starts);
    let [left, right] = sample(starts[0]);
    for trace in [
        Trace {
            split: Split::Challenge,
            ..left.trace
        },
        Trace {
            plan: id("other"),
            ..left.trace
        },
        Trace {
            start: id("b"),
            ..left.trace
        },
        Trace {
            action: id("drive1"),
            ..left.trace
        },
        Trace {
            run: Id::default(),
            ..left.trace
        },
        Trace {
            run: right.trace.run,
            ..left.trace
        },
    ] {
        let mut forged = left;
        forged.trace = trace;
        forged.decisions.iter_mut().for_each(|d| d.trace = trace);
        assert_eq!(
            p.compare([[forged, right]]),
            Err(Error::WrongTrace(starts[0]))
        );
        let mut stale = left;
        stale.decisions[0].trace = trace;
        assert_eq!(
            p.compare([[stale, right]]),
            Err(Error::WrongDecision(starts[0]))
        );
    }
    let mut swapped = left;
    swapped.decisions.swap(0, 1);
    assert_eq!(
        p.compare([[swapped, right]]),
        Err(Error::WrongDecision(starts[0]))
    );
}

#[test]
fn unchanged_versions_cannot_disagree_with_themselves() {
    let starts = [id("a")];
    let mut p = plan(&starts);
    let [left, mut right] = sample(starts[0]);
    p.actions[1] = p.actions[0];
    assert!(p.compare([[left, left]]).is_ok());
    right = Trial {
        truth: right.truth,
        ..left
    };
    assert_eq!(
        p.compare([[left, right]]),
        Err(Error::InconsistentReplay(starts[0]))
    );
    p.verifiers[1] = p.verifiers[0];
    let mut repeated = left;
    repeated.decisions[1].verifier = p.verifiers[0];
    assert_eq!(
        p.compare([[repeated; 2]]),
        Err(Error::InconsistentReplay(starts[0]))
    );
    repeated.decisions[1] = repeated.decisions[0];
    assert!(p.compare([[repeated; 2]]).is_ok());
}
