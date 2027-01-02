use weftlark::{
    Grade::*,
    Id,
    sensor_view::{Binding, Reading},
};
use weftlark_supervision::model_revision::{
    Arm::*,
    Refusal::{Closed, Invalid, Obsolete},
    *,
};

fn id(name: &str) -> Id {
    Id::new(name).unwrap()
}

fn counts(queries: u32, delivered: u32) -> Counts {
    Counts { queries, delivered }
}

fn plan(channels: &[Id]) -> Plan<'_> {
    Plan {
        key: Key {
            question: id("q"),
            model: id("new"),
            snapshot: id("snapshot"),
            source: Binding {
                run: id("r"),
                view: id("view"),
                epoch: id("epoch"),
                clock: id("clock"),
            },
        },
        channels,
        first: 7,
        last: 7,
        cut_ns: 3,
        until_ns: 5,
        limit: 1,
        masked: false,
    }
}

fn history<'a>(key: Key, frames: &'a [Frame<'a>]) -> History<'a> {
    History {
        source: key.source,
        snapshot: key.snapshot,
        frames,
    }
}

fn substitutions(key: Key, replacement: Id) -> [Key; 7] {
    let mut keys = [key; 7];
    keys[0].question = replacement;
    keys[1].model = replacement;
    keys[2].snapshot = replacement;
    keys[3].source.run = replacement;
    keys[4].source.view = replacement;
    keys[5].source.epoch = replacement;
    keys[6].source.clock = replacement;
    keys
}

#[test]
fn recheck_each_binding_on_install_read_and_answer() {
    let x = id("x");
    let channels = [x];
    let p = plan(&channels);
    let frames = [Frame {
        seq: 7,
        sampled_ns: 1,
        ready_ns: 3,
        readings: &[Reading {
            name: x,
            value: Some(0),
        }],
    }];
    let original = || history(p.key, &frames);
    for key in substitutions(p.key, Id::default()) {
        assert_eq!(
            Window::open(Plan { key, ..p }, original()).err(),
            Some(Invalid)
        );
    }
    for key in substitutions(p.key, id("changed")) {
        if key.snapshot != p.key.snapshot || key.source != p.key.source {
            assert_eq!(
                Window::open(p, history(key, &frames)).err(),
                Some(Refusal::History)
            );
        }
        let mut before = Window::open(p, original()).unwrap();
        assert_eq!(before.read(Some(key), 3, x, 7), Err(Obsolete));
        assert_eq!(before.finish(Some(p.key), 3), Err(Closed));
        let mut after = Window::open(p, original()).unwrap();
        assert_eq!(after.read(Some(p.key), 3, x, 7), Ok(Some(0)));
        assert_eq!(after.finish(Some(key), 4), Err(Obsolete));
        assert_eq!(after.finish(Some(p.key), 4), Err(Closed));
    }
}

#[test]
fn equal_values_do_not_validate_swapped_channels() {
    let channels = [id("wrist-left"), id("wrist_left")];
    let p = plan(&channels);
    let [x, y] = channels.map(|name| Reading {
        name,
        value: Some(7),
    });
    for (readings, valid) in [([x, y], true), ([y, x], false), ([x, x], false)] {
        let frames = [Frame {
            seq: 7,
            sampled_ns: 0,
            ready_ns: 0,
            readings: &readings,
        }];
        let result = Window::open(p, history(p.key, &frames));
        if valid {
            let mut w = result.unwrap();
            assert_eq!(w.read(Some(p.key), 3, x.name, 7), Ok(Some(7)));
            assert_eq!(w.finish(Some(p.key), 3), Ok(counts(1, 1)));
            assert_eq!(w.read(None, 3, y.name, 7), Err(Closed));
        } else {
            assert_eq!(result.err(), Some(Refusal::History));
        }
    }
    for bad in [&[][..], &[Id::default()], &[x.name, x.name]] {
        assert_eq!(
            Window::open(plan(bad), history(p.key, &[])).err(),
            Some(Invalid)
        );
    }
}

#[test]
fn query_histories_must_match_through_the_first_value_including_zero() {
    let x = Exchange {
        request: id("x"),
        value: None,
    };
    let y = Exchange {
        request: id("y"),
        value: None,
    };
    let zero = Exchange {
        value: Some(0),
        ..x
    };
    let invalid = Exchange {
        request: Id::default(),
        ..x
    };
    assert_eq!(common_prefix(&[], &[]), Ok(None));
    assert_eq!(common_prefix(&[x, y], &[x, y]), Ok(None));
    assert_eq!(common_prefix(&[x], &[zero, y]), Ok(Some(0)));
    assert_eq!(common_prefix(&[y, x, y], &[y, zero]), Ok(Some(1)));
    assert_eq!(common_prefix(&[x, x], &[y, zero]), Err(0));
    assert_eq!(common_prefix(&[y, y], &[y, zero]), Err(1));
    assert_eq!(common_prefix(&[y], &[y, zero]), Err(1));
    assert_eq!(common_prefix(&[y, x], &[y]), Err(1));
    assert_eq!(common_prefix(&[x, zero], &[zero]), Err(1));
    assert_eq!(common_prefix(&[x], &[zero, invalid]), Err(1));
    assert_eq!(common_prefix(&[x, invalid], &[zero]), Err(1));
}

fn study(starts: &[Id]) -> Study<'_> {
    Study {
        id: id("holdout"),
        baseline: id("old"),
        revised: id("new"),
        starts,
    }
}

fn sample(start: Id) -> [Trial; 3] {
    let trial = |arm, name, truth, verdict, calls, reads| Trial {
        study: id("holdout"),
        start,
        arm,
        model: id(if arm == Baseline { "old" } else { "new" }),
        run: id(name),
        first_call: Some(id("prefix")),
        calls,
        reads,
        outcome: Outcome {
            path: id(name),
            truth,
            verdict,
        },
    };
    [
        trial(Baseline, "b", Fail, Pass, 1, counts(0, 0)),
        trial(Masked, "m", Pass, Unknown, 1, counts(2, 0)),
        trial(Revised, "n", Pass, Pass, 2, counts(3, 1)),
    ]
}

#[test]
fn no_partial_report_for_a_missing_reordered_or_reused_trial() {
    let starts = [id("a"), id("b")];
    let [a, b] = starts.map(sample);
    let s = study(&starts);
    assert_eq!(s.compare([a]), Err(Error::Missing(starts[1])));
    assert_eq!(s.compare([a, b, b]), Err(Error::Extra));
    assert_eq!(s.compare([b, a]), Err(Error::Binding(starts[0])));
    assert_eq!(s.compare([a, a]), Err(Error::Binding(starts[1])));
    for bad in [
        &[][..],
        &[starts[0]; 2],
        &[starts[1], starts[0]],
        &[Id::default()],
    ] {
        assert_eq!(study(bad).compare([a, b]), Err(Error::Plan));
    }
    let mut same = study(&starts);
    same.revised = same.baseline;
    assert_eq!(same.compare([a, b]), Err(Error::Plan));
    let substitutions: [fn(&mut Trial, Trial); 7] = [
        |t, _| t.study = id("training"),
        |t, _| t.start = id("a"),
        |t, other| t.arm = other.arm,
        |t, _| t.model = id("other"),
        |t, other| t.run = other.run,
        |t, _| t.run = Id::default(),
        |t, _| t.outcome.path = Id::default(),
    ];
    for i in 0..3 {
        for replace in substitutions {
            let mut row = b;
            replace(&mut row[i], b[(i + 1) % 3]);
            assert_eq!(s.compare([a, row]), Err(Error::Binding(starts[1])));
        }
    }
}

#[test]
fn separate_physical_rescue_from_new_confirmation_and_keep_uncalled_starts() {
    let starts = [id("a"), id("b")];
    let [a, mut b] = starts.map(sample);
    for t in &mut b {
        t.first_call = None;
        t.calls = 0;
        t.reads = counts(0, 0);
        t.outcome = Outcome {
            path: id("early"),
            truth: Unknown,
            verdict: Pass,
        };
    }
    let s = study(&starts);
    let r = s.compare([a, b]).unwrap();
    assert_eq!((r.starts, r.not_called), (2, 1));
    assert_eq!(r.confirmations, [1, 1, 0, 0, 0, 0, 0, 0]);
    assert_eq!(r.count(Baseline, Fail, Pass), 1);
    assert_eq!(r.count(Masked, Pass, Unknown), 1);
    assert_eq!(r.count(Revised, Unknown, Pass), 1);
    assert_eq!(r.overall.truth_unknown, 1);
    assert_eq!(r.masked_change.rescued, 1);
    assert_eq!(r.masked_change.newly_confirmed, 0);
    assert_eq!(r.added_information.rescued, 0);
    assert_eq!(r.added_information.newly_confirmed, 1);
    b[0].outcome.path = id("other");
    assert_eq!(s.compare([a, b]), Err(Error::Divergence(starts[1])));
    b[0].outcome = b[1].outcome;
    b[1].reads = counts(1, 0);
    b[2].reads = counts(1, 0);
    assert_eq!(s.compare([a, b]), Err(Error::Exposure(starts[1])));
}

#[test]
fn check_entry_and_query_permissions_even_for_a_complete_row() {
    let starts = [id("a")];
    let s = study(&starts);
    let row = sample(starts[0]);
    let mut missing = row;
    for t in &mut missing {
        t.first_call = Some(Id::default());
    }
    assert_eq!(s.compare([missing]), Err(Error::Opportunity(starts[0])));
    for i in 0..3 {
        for prefix in [None, Some(id("other"))] {
            let mut bad = row;
            bad[i].first_call = prefix;
            assert_eq!(s.compare([bad]), Err(Error::Opportunity(starts[0])));
        }
        let mut bad = row;
        bad[i].calls = 0;
        assert_eq!(s.compare([bad]), Err(Error::Opportunity(starts[0])));
    }
    for (i, reads) in [
        (0, counts(1, 0)),
        (1, counts(2, 1)),
        (2, counts(1, 2)),
        (1, counts(0, 0)),
        (2, counts(0, 0)),
    ] {
        let mut bad = row;
        bad[i].reads = reads;
        assert_eq!(s.compare([bad]), Err(Error::Exposure(starts[0])));
    }
}

#[test]
fn no_extra_information_requires_identical_revised_runs() {
    let starts = [id("a")];
    let s = study(&starts);
    let [b, m, mut n] = sample(starts[0]);
    n.calls = m.calls;
    n.reads = m.reads;
    n.outcome = m.outcome;
    assert!(s.compare([[b, m, n]]).is_ok());
    let changes: [fn(&mut Trial); 5] = [
        |t| t.calls += 1,
        |t| t.reads.queries -= 1,
        |t| t.outcome.path = id("other"),
        |t| t.outcome.truth = Fail,
        |t| t.outcome.verdict = Pass,
    ];
    for change in changes {
        let mut bad = n;
        change(&mut bad);
        assert_eq!(s.compare([[b, m, bad]]), Err(Error::Divergence(starts[0])));
    }
}
