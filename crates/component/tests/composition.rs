//! Composition 1 traces and nested calls through the public component API.
use serde_json::Value;
use weftlark::{Grade, Grade::*, MAX_TIME};
use weftlark_component::composition::{Contract, Entry, Error, Node, Report, State};

fn contract(call: u8, subject: u8, until_ns: u64) -> Contract {
    Contract {
        call: [call; 32],
        subject: [subject; 32],
        until_ns,
    }
}

fn root() -> Entry {
    Entry::root(contract(1, 1, 100)).unwrap()
}

fn state(result: Grade, released: bool) -> State {
    State { result, released }
}

fn fact(call: u8, evidence: u8, state: State) -> Report {
    Report {
        call: [call; 32],
        evidence: [evidence; 32],
        state,
    }
}

fn alias(value: &Value) -> u8 {
    value.as_u64().unwrap().try_into().unwrap()
}

fn children(rows: &Value) -> impl Iterator<Item = Contract> {
    rows.as_array().unwrap().iter().map(|row| {
        let [call, subject, end] = row.as_array().unwrap().as_slice() else {
            panic!("invalid contract {row}");
        };
        contract(alias(call), alias(subject), end.as_u64().unwrap())
    })
}

fn read_state(result: &Value, released: &Value) -> State {
    let grade = match result.as_str().unwrap() {
        "pass" => Pass,
        "fail" => Fail,
        "unknown" => Unknown,
        _ => panic!("unknown result {result}"),
    };
    state(grade, released.as_bool().unwrap())
}

#[test]
fn composition_traces() {
    let data: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/runtime/composition-v1-cases.json"
    ))
    .unwrap();
    assert_eq!(data["composition"], "1");
    let invalid = data["invalid"].as_array().unwrap();
    assert!(!invalid.is_empty());
    for rows in invalid {
        assert!(Node::new(root(), children(rows)).is_err(), "{rows}");
    }
    let cases = data["cases"].as_array().unwrap();
    assert!(!cases.is_empty());
    for case in cases {
        let id = case["id"].as_str().unwrap();
        let mut node = Node::new(root(), children(&case["children"])).unwrap();
        let steps = case["steps"].as_array().unwrap();
        assert!(!steps.is_empty(), "{id}");
        for (i, row) in steps.iter().enumerate() {
            let (expected, input) = row.as_array().unwrap().split_last().unwrap();
            let proof = u8::try_from(i + 1).unwrap();
            let accepted = match (input[0].as_str().unwrap(), &input[1..]) {
                ("issue", [call, now]) => {
                    node.issue([alias(call); 32], now.as_u64().unwrap()).is_ok()
                }
                ("stop", []) => {
                    node.stop();
                    node.stopped()
                }
                ("unused", [call]) => node.unused([alias(call); 32], [proof; 32]).is_ok(),
                ("local", [result, done]) => {
                    node.local(fact(1, proof, read_state(result, done))).is_ok()
                }
                ("receive", [call, result, done]) => node
                    .receive(fact(alias(call), proof, read_state(result, done)))
                    .is_ok(),
                ("state", []) => {
                    assert_eq!(
                        node.state(),
                        read_state(&expected[0], &expected[1]),
                        "{id} step {} {row}",
                        i + 1
                    );
                    continue;
                }
                _ => panic!("{id} unknown step {row}"),
            };
            assert_eq!(
                accepted,
                expected.as_bool().unwrap(),
                "{id} step {} {row}",
                i + 1
            );
        }
    }
}

#[test]
fn deadlines_obey_the_execution_clock_and_the_whole_path() {
    for end in [0, MAX_TIME + 1] {
        assert!(Entry::root(contract(1, 1, end)).is_err());
    }
    let max = Entry::root(contract(0, 0, MAX_TIME)).unwrap();
    let mut zero = Node::new(max, []).unwrap();
    zero.stop();
    zero.local(fact(0, 0, state(Pass, true))).unwrap();
    assert_eq!(zero.state(), state(Pass, true));

    let start_child = || {
        let mut parent = Node::new(root(), [contract(2, 2, 80)]).unwrap();
        let entry = parent.issue([2; 32], 50).unwrap();
        (parent, entry)
    };
    for invalid in [
        contract(1, 3, 70), // ancestor call
        contract(3, 1, 70), // ancestor subject
        contract(3, 3, 50), // already expired at issue
        contract(3, 3, 81), // within the root deadline only
    ] {
        let (_parent, entry) = start_child();
        assert!(Node::new(entry, [invalid]).is_err(), "{invalid:?}");
    }
    // Two roles on one subject have independent call bindings.
    let (_parent, entry) = start_child();
    let mut child = Node::new(entry, [contract(3, 4, 60), contract(4, 4, 80)]).unwrap();
    assert_eq!(child.contract(), contract(2, 2, 80));
    // An out-of-range clock value cannot poison the next legal reading.
    assert!(matches!(
        child.issue([3; 32], MAX_TIME + 1),
        Err(Error::Clock)
    ));
    assert!(matches!(child.issue([3; 32], 49), Err(Error::Clock)));
    assert!(matches!(child.issue([3; 32], 60), Err(Error::Deadline)));
    assert!(matches!(child.issue([4; 32], 59), Err(Error::Clock)));
    assert!(child.issue([4; 32], 60).is_ok());
}

#[test]
fn a_closed_branch_keeps_its_bindings_and_a_failed_start_still_owes_an_exit() {
    let mut parent = Node::new(root(), [contract(2, 2, 80), contract(3, 3, 90)]).unwrap();
    let mut left = Node::new(parent.issue([2; 32], 1).unwrap(), [contract(4, 4, 70)]).unwrap();
    left.stop();
    left.unused([4; 32], [10; 32]).unwrap();
    left.local(fact(2, 11, state(Pass, true))).unwrap();
    parent.receive(left.report([12; 32])).unwrap();
    drop(left);

    let right = parent.issue([3; 32], 2).unwrap();
    assert!(matches!(
        Node::new(right, [contract(4, 5, 60)]),
        Err(Error::Duplicate)
    ));
    parent.stop();
    parent.local(fact(1, 13, state(Pass, true))).unwrap();
    assert_eq!(parent.unused([3; 32], [14; 32]), Err(Error::Consumed));
    assert_eq!(parent.state(), state(Unknown, false));
    parent.receive(fact(3, 15, state(Unknown, true))).unwrap();
    assert_eq!(parent.state(), state(Unknown, true));
}

#[test]
fn stopping_closes_descendants_but_each_level_must_account_for_its_own_exit() {
    let mut parent = Node::new(root(), [contract(2, 2, 80), contract(3, 3, 90)]).unwrap();
    let mut left = Node::new(parent.issue([2; 32], 1).unwrap(), []).unwrap();
    left.stop();
    left.local(fact(2, 10, state(Pass, true))).unwrap();
    parent.receive(left.report([11; 32])).unwrap();

    let mut right = Node::new(
        parent.issue([3; 32], 2).unwrap(),
        [contract(4, 4, 70), contract(5, 5, 80)],
    )
    .unwrap();
    let mut leaf = Node::new(right.issue([4; 32], 3).unwrap(), []).unwrap();
    assert!(!leaf.stopped());
    parent.stop();
    parent.stop();
    assert!(right.stopped() && leaf.stopped());
    assert!(right.issue([5; 32], 4).is_err());
    assert!(right.unused([5; 32], [12; 32]).is_err());
    assert!(leaf.local(fact(4, 13, state(Pass, true))).is_err());
    assert!(parent.local(left.report([11; 32])).is_err());
    parent.local(fact(1, 14, state(Pass, true))).unwrap();

    right.stop();
    right.local(fact(3, 15, state(Pass, true))).unwrap();
    right.unused([5; 32], [12; 32]).unwrap();
    assert!(right.receive(fact(5, 16, state(Pass, true))).is_err());
    assert_eq!(right.proofs([5; 32]), Ok((None, Some([12; 32]))));
    assert!(right.unused([4; 32], [17; 32]).is_err());
    assert_eq!(right.state(), state(Unknown, false));
    leaf.stop();
    leaf.local(fact(4, 13, state(Pass, true))).unwrap();
    assert!(parent.receive(leaf.report([18; 32])).is_err());
    right.receive(leaf.report([18; 32])).unwrap();
    assert_eq!(parent.state(), state(Unknown, false));
    parent.receive(right.report([19; 32])).unwrap();
    assert_eq!(parent.state(), state(Unknown, true));

    leaf.local(fact(4, 20, state(Fail, false))).unwrap();
    right.receive(leaf.report([21; 32])).unwrap();
    parent.receive(right.report([22; 32])).unwrap();
    assert_eq!(parent.state(), state(Fail, true));
    // Each level can trace the later violation and the earlier exit separately.
    assert_eq!(leaf.proofs([4; 32]), Ok((Some([20; 32]), Some([13; 32]))));
    assert_eq!(right.proofs([4; 32]), Ok((Some([21; 32]), Some([18; 32]))));
    assert_eq!(parent.proofs([3; 32]), Ok((Some([22; 32]), Some([19; 32]))));
    assert_eq!(parent.proofs([4; 32]), Err(Error::WrongCall));
}

fn states() -> impl Iterator<Item = State> {
    [Unknown, Pass, Fail]
        .into_iter()
        .flat_map(|result| [false, true].map(|released| state(result, released)))
}

#[test]
fn duplicate_and_reordered_facts_preserve_violations_and_release_for_each_slot() {
    for first in states() {
        for second in states() {
            let mut parent = Node::new(root(), [contract(2, 2, 80)]).unwrap();
            let mut child = Node::new(parent.issue([2; 32], 0).unwrap(), []).unwrap();
            parent.stop();
            child.stop();
            parent.local(fact(1, 10, state(Pass, true))).unwrap();
            for (proof, value) in [(11, first), (12, second), (11, first)] {
                let report = fact(2, proof, value);
                child.local(report).unwrap();
                parent.receive(report).unwrap();
            }
            let result = match (first.result, second.result) {
                (Fail, _) | (_, Fail) => Fail,
                (Pass, _) | (_, Pass) => Pass,
                _ => Unknown,
            };
            let expected = state(result, first.released || second.released);
            assert_eq!(child.state(), expected, "{first:?} {second:?}");
            assert_eq!(parent.state(), expected, "{first:?} {second:?}");
        }
    }
}

fn nested([owner, team, left, right]: [State; 4]) -> State {
    let mut parent = Node::new(root(), [contract(2, 2, 80)]).unwrap();
    let mut group = Node::new(
        parent.issue([2; 32], 0).unwrap(),
        [contract(3, 3, 60), contract(4, 4, 60)],
    )
    .unwrap();
    for (call, value) in [(4, right), (3, left)] {
        let mut leaf = Node::new(group.issue([call; 32], 0).unwrap(), []).unwrap();
        leaf.stop();
        leaf.local(fact(call, call + 10, value)).unwrap();
        group.receive(leaf.report([call + 20; 32])).unwrap();
    }
    group.stop();
    group.local(fact(2, 12, team)).unwrap();
    parent.stop();
    parent.local(fact(1, 11, owner)).unwrap();
    let report = group.report([22; 32]);
    assert_eq!(report, fact(2, 22, group.state()));
    parent.receive(report).unwrap();
    parent.state()
}

#[test]
fn three_levels_and_two_branches_match_all_four_independent_requirements() {
    for owner in states() {
        for team in states() {
            for left in states() {
                for right in states() {
                    let all = [owner, team, left, right];
                    let result = if all.iter().any(|s| s.result == Fail) {
                        Fail
                    } else if all.iter().all(|s| s.result == Pass) {
                        Pass
                    } else {
                        Unknown
                    };
                    let expected = state(result, all.iter().all(|s| s.released));
                    assert_eq!(nested(all), expected, "{all:?}");
                }
            }
        }
    }
}
