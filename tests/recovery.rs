//! Receiver API checks. The host owns a single task-wide evidence ledger.
use std::collections::BTreeSet;
use weftlark::Grade::{Fail, Pass, Unknown};
use weftlark::recovery::{Assessment, Binding, Decision, Event, Origin, Plan, Selection, Task};

fn id(n: u8) -> [u8; 32] {
    [n; 32]
}

fn assessment(binding: Binding, sample_ns: u64, proof: u8) -> Assessment {
    Assessment {
        binding,
        sample_ns,
        proof: id(proof),
        actual: Pass,
        effect: Fail,
        goal: Fail,
        history: Pass,
        exit: Pass,
    }
}

fn selection(binding: Binding, after: u8, snapshot: u8, sample_ns: u64) -> Selection {
    Selection {
        plan: Plan {
            binding,
            after: id(after),
            origin: Origin::Procedure,
            method: id(80),
            route: id(81),
            hypotheses: None,
            snapshot: id(snapshot),
            sample_ns,
            until_ns: 90,
            need_ns: 5,
        },
        id: id(90),
        current: Some(id(90)),
        identity: Pass,
        entry: Pass,
        coverage: Pass,
        authority: Pass,
    }
}

#[test]
fn invalid_events_do_not_advance_the_receiver() {
    let mut task = Task::new(id(1), 0, 100, 3).unwrap();
    let binding = task.binding();
    let mut ledger = BTreeSet::new();
    let first = assessment(binding, 9, 2);
    assert_eq!(
        task.apply(10, Event::Assess(&first), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Unmet
    );

    let changed = Assessment {
        actual: Fail,
        ..assessment(binding, 14, 3)
    };
    assert!(
        task.apply(15, Event::Assess(&changed), |p| ledger.insert(p))
            .is_err()
    );
    assert_eq!(task.status(10).unwrap().decision, Decision::Unmet);
    assert!(!ledger.contains(&id(3)));

    let duplicate = assessment(binding, 14, 2);
    assert!(
        task.apply(15, Event::Assess(&duplicate), |p| ledger.insert(p))
            .is_err()
    );
    let valid = assessment(binding, 14, 3);
    assert_eq!(
        task.apply(15, Event::Assess(&valid), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Unmet
    );
}

#[test]
fn rejected_snapshots_are_consumed_and_old_bindings_cannot_reopen() {
    let mut task = Task::new(id(1), 0, 100, 3).unwrap();
    let mut ledger = BTreeSet::new();
    let first_binding = task.binding();
    let first = assessment(first_binding, 9, 2);
    let _ = task
        .apply(10, Event::Assess(&first), |p| ledger.insert(p))
        .unwrap();
    let mut stale = selection(first_binding, 2, 3, 19);
    stale.current = None;
    assert_eq!(
        task.apply(20, Event::Select(&stale), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Stale
    );
    let reused = selection(first_binding, 2, 3, 29);
    assert!(
        task.apply(30, Event::Select(&reused), |p| ledger.insert(p))
            .is_err()
    );
    assert_eq!(task.status(20).unwrap().decision, Decision::Unmet);
    let fresh = selection(first_binding, 2, 4, 29);
    let report = task
        .apply(30, Event::Select(&fresh), |p| ledger.insert(p))
        .unwrap();
    assert_eq!(report.decision, Decision::Selected);
    assert_eq!(report.binding.attempt, 2);
    assert_eq!(report.binding.run, id(90));
    assert_eq!(report.exit, Unknown);
    let old = assessment(first_binding, 34, 5);
    assert!(
        task.apply(35, Event::Assess(&old), |p| ledger.insert(p))
            .is_err()
    );
    assert_eq!(task.binding(), report.binding);
    let second = assessment(report.binding, 34, 5);
    assert_eq!(
        task.apply(35, Event::Assess(&second), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Unmet
    );
}

#[test]
fn budget_and_late_violation_are_independent_of_success() {
    let mut task = Task::new(id(1), 0, 100, 2).unwrap();
    let mut ledger = BTreeSet::new();
    let first_binding = task.binding();
    let first = assessment(first_binding, 9, 2);
    let _ = task
        .apply(10, Event::Assess(&first), |p| ledger.insert(p))
        .unwrap();
    let plan = selection(first_binding, 2, 3, 19);
    let second_binding = task
        .apply(20, Event::Select(&plan), |p| ledger.insert(p))
        .unwrap()
        .binding;
    let second = assessment(second_binding, 29, 4);
    assert_eq!(
        task.apply(30, Event::Assess(&second), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Budget
    );
    let success = Assessment {
        goal: Pass,
        ..assessment(second_binding, 39, 5)
    };
    assert_eq!(
        task.apply(40, Event::Assess(&success), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Verified
    );
    let late = Event::Violation {
        task: first_binding.task,
        attempt: 1,
        proof: id(6),
    };
    let report = task.apply(120, late, |p| ledger.insert(p)).unwrap();
    assert_eq!(report.decision, Decision::Violation);
    assert_eq!(report.goal, Fail);
    assert_eq!(report.binding, second_binding);
    assert_eq!(task.status(121).unwrap().decision, Decision::Violation);
}

#[test]
fn failed_exit_can_be_verified_later_and_history_failure_latches() {
    let mut task = Task::new(id(1), 0, 100, 2).unwrap();
    let mut ledger = BTreeSet::new();
    let binding = task.binding();
    let first = Assessment {
        exit: Fail,
        ..assessment(binding, 9, 2)
    };
    assert_eq!(
        task.apply(10, Event::Assess(&first), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Outstanding
    );
    let second = assessment(binding, 14, 3);
    assert_eq!(
        task.apply(15, Event::Assess(&second), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Unmet
    );
    let conflict = Assessment {
        actual: Fail,
        effect: Unknown,
        history: Fail,
        exit: Unknown,
        ..assessment(binding, 19, 4)
    };
    assert!(
        task.apply(20, Event::Assess(&conflict), |p| ledger.insert(p))
            .is_err()
    );
    let violation = Assessment {
        history: Fail,
        ..assessment(binding, 19, 4)
    };
    assert_eq!(
        task.apply(20, Event::Assess(&violation), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Violation
    );
    let later = Assessment {
        goal: Pass,
        ..assessment(binding, 24, 5)
    };
    let report = task
        .apply(25, Event::Assess(&later), |p| ledger.insert(p))
        .unwrap();
    assert_eq!(report.decision, Decision::Violation);
    assert_eq!(report.goal, Fail);
}

#[test]
fn late_violation_does_not_erase_confirmed_evidence() {
    let mut task = Task::new(id(1), 0, 100, 2).unwrap();
    let binding = task.binding();
    let mut ledger = BTreeSet::new();
    let success = Assessment {
        goal: Pass,
        exit: Fail,
        ..assessment(binding, 9, 2)
    };
    assert_eq!(
        task.apply(10, Event::Assess(&success), |p| ledger.insert(p))
            .unwrap()
            .decision,
        Decision::Verified
    );
    let late = Assessment {
        goal: Pass,
        history: Fail,
        exit: Pass,
        ..assessment(binding, 109, 3)
    };
    let report = task
        .apply(110, Event::Assess(&late), |p| ledger.insert(p))
        .unwrap();
    assert_eq!(report.decision, Decision::Violation);
    assert_eq!(report.exit, Pass);
    let conflicting = Assessment {
        goal: Pass,
        exit: Unknown,
        ..assessment(binding, 119, 4)
    };
    assert!(
        task.apply(120, Event::Assess(&conflicting), |p| ledger.insert(p))
            .is_err()
    );
    assert_eq!(task.status(110).unwrap().exit, Pass);
}
