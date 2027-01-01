//! Black-box checks for a conditional distribution over independent roots.
use std::cell::Cell;
use weftlark::Grade;
use weftlark_grove::empirical::Outcome::{Completed, Failed, Unknown};
use weftlark_grove::empirical::{Error, Model, Outcome, Sample, Tally};

type Scope = (&'static str, u8);
const SCOPE: Scope = ("fog", 1);

fn sample<R>(root: R, outcome: Outcome<bool>) -> Sample<Scope, R, bool> {
    Sample {
        scope: SCOPE,
        root,
        outcome,
    }
}

fn done(ticks: u64, value: bool) -> Outcome<bool> {
    Completed { ticks, value }
}

fn fit<const N: usize>(outcomes: [Outcome<bool>; N]) -> Model<Scope, usize, bool> {
    let rows = outcomes.into_iter().enumerate().map(|(r, o)| sample(r, o));
    Model::fit(SCOPE, (0..N).rev(), rows).unwrap()
}

#[test]
fn every_declared_root_needs_exactly_one_row() {
    let error = |roots: &[u8], observed: &[u8]| {
        let rows = observed.iter().map(|&r| sample(r, Unknown));
        Model::fit(SCOPE, roots.iter().copied(), rows).unwrap_err()
    };
    assert_eq!(error(&[], &[]), Error::Empty);
    assert_eq!(error(&[1, 1], &[1]), Error::DuplicateRoot);
    assert_eq!(error(&[1, 2], &[1, 1]), Error::DuplicateRoot);
    assert_eq!(error(&[1, 2], &[1, 3]), Error::UnexpectedRoot);
    assert_eq!(error(&[1, 2], &[1]), Error::MissingRoot);
}

#[test]
fn condition_and_revision_must_match_at_fit_query_and_review() {
    let model = fit([done(1, true)]);
    for scope in [("clear", 1), ("fog", 2)] {
        let mut row = sample(2, Unknown);
        row.scope = scope;
        let mismatch = Model::fit(SCOPE, [2], [row.clone()]);
        assert_eq!(mismatch.unwrap_err(), Error::DifferentScope);
        let query = model.estimate(&scope, |_, _| unreachable!());
        assert_eq!(query, Err(Error::DifferentScope));
        let other = Model::fit(scope, [2], [row]).unwrap();
        assert_eq!(model.check_holdout(&other), Err(Error::DifferentScope));
    }
}

#[test]
fn holdout_checks_full_source_and_root_identity_even_for_missing_evidence() {
    let roots = [("a", 1), ("a", 2)];
    let rows = [sample(roots[0], Failed), sample(roots[1], Unknown)];
    let model = Model::fit(SCOPE, roots, rows).unwrap();
    let tally = model.estimate(&SCOPE, |_, _| unreachable!()).unwrap();
    assert_eq!((tally.passed, tally.failed, tally.unknown), (0, 1, 1));
    let holdout = |root| Model::fit(SCOPE, [root], [sample(root, done(1, true))]).unwrap();
    for root in roots {
        assert_eq!(model.check_holdout(&holdout(root)), Err(Error::ReusedRoot));
    }
    assert_eq!(model.check_holdout(&holdout(("b", 2))), Ok(()));
}

#[test]
fn equal_marginals_can_have_different_on_time_intact_deliveries() {
    let count = |fast_intact: bool| {
        let model = fit([done(2, fast_intact), done(8, !fast_intact)]);
        let score = |ticks, &intact: &bool| match (ticks, intact) {
            (0..=3, true) => Grade::Pass,
            _ => Grade::Fail,
        };
        model.estimate(&SCOPE, score).unwrap().passed
    };
    assert_eq!(count(false), 0);
    assert_eq!(count(true), 1);
}

#[test]
fn grade_each_distinct_pair_once_and_weight_by_its_frequency() {
    let model = fit([
        done(2, true),
        done(2, false),
        done(8, true),
        Failed,
        done(2, true),
        done(8, true),
        Unknown,
        done(2, false),
        done(8, true),
    ]);
    let calls = Cell::new(0);
    let tally = model
        .estimate(&SCOPE, |ticks, &intact| {
            calls.set(calls.get() + 1);
            match (ticks, intact) {
                (2, true) => Grade::Pass,
                (2, false) => Grade::Fail,
                (8, true) => Grade::Unknown,
                _ => unreachable!(),
            }
        })
        .unwrap();
    assert_eq!(calls.get(), 3);
    assert_eq!(
        tally,
        Tally {
            passed: 2,
            failed: 3,
            unknown: 4
        }
    );
}
