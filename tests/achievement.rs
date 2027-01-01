use weftlark::{
    Grade::{Fail as F, Pass as P, Unknown as U},
    achievement::{Milestone, Progress, review},
};

#[test]
fn discarded_changes_leave_no_trace_in_any_column() {
    let mut state = [P, F, F].map(Milestone::new);
    let initial = state;
    assert_eq!(
        review(&mut state, &[F, P, U], P, false),
        Some(Progress {
            lost: 1,
            first: 1,
            unknown: 1,
            ..Progress::default()
        })
    );
    assert_eq!(state, initial);
    let gain = review(&mut state, &[P, P, P], P, true).unwrap();
    assert_eq!((gain.first, gain.credit), (2, 2));
    assert_eq!(state.map(|point| point.current()), [P, P, P]);
}

#[test]
fn uncredited_retained_passes_cannot_be_farmed_by_rollback() {
    for check in [F, U] {
        let mut state = [Milestone::new(F); 2];
        let gain = review(&mut state, &[P, F], check, true).unwrap();
        assert_eq!((gain.first, gain.credit), (1, 0));
        assert_eq!(review(&mut state, &[F, F], P, true).unwrap().lost, 1);
        let both = review(&mut state, &[P, P], P, true).unwrap();
        assert_eq!((both.restored, both.first, both.credit), (1, 1, 1));
        assert_eq!(
            review(&mut state, &[P, P], P, true),
            Some(Progress::default())
        );
    }
}

#[test]
fn one_loss_or_unresolved_column_blocks_the_entire_credit() {
    for (before, after, lost, unknown) in [(P, F, 1, 0), (U, P, 0, 1), (U, U, 0, 1), (P, U, 0, 1)] {
        let mut state = [F, F, before].map(Milestone::new);
        let result = review(&mut state, &[P, P, after], P, true).unwrap();
        assert_eq!((result.lost, result.unknown), (lost, unknown));
        assert_eq!((result.first, result.credit), (2, 0));
        assert_eq!(state[2].current(), after);
    }
}

#[test]
fn a_historical_gap_obscures_first_success_but_cannot_erase_a_known_pass() {
    let mut state = [P, F, F].map(Milestone::new);
    assert_eq!(review(&mut state, &[U, U, F], P, true).unwrap().unknown, 2);
    assert_eq!(review(&mut state, &[F; 3], P, true).unwrap().unknown, 2);
    for _ in 0..512 {
        assert_eq!(
            review(&mut state, &[F; 3], P, true),
            Some(Progress::default())
        );
    }
    let result = review(&mut state, &[P; 3], P, true).unwrap();
    assert_eq!(
        (result.restored, result.unknown, result.first, result.credit),
        (1, 1, 1, 0)
    );
}

#[test]
fn invalid_width_never_partially_updates_history() {
    assert_eq!(review(&mut [], &[], P, true), None);
    let mut state = [Milestone::new(F); 513];
    for size in [0, 512, 514] {
        let before = state;
        assert_eq!(review(&mut state, &vec![P; size], P, true), None);
        assert_eq!(state, before);
    }
    assert_eq!(review(&mut state, &[P; 513], P, true).unwrap().credit, 513);
}
