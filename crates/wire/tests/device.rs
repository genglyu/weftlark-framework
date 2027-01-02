use serde_json::{Value, json};
use weftlark::device::{Delivery, Ledger};
use weftlark::{Buffer, Id, Key, Values, Write};

fn key() -> Key {
    Key {
        resource: Id::new("port").unwrap(),
        task: Id::new("job").unwrap(),
        generation: 2,
    }
}

fn command(seq: u32) -> Write {
    Write {
        key: key(),
        seq,
        starts_ns: 5,
        ends_ns: 10,
        values: Values::from_slice(&[1]).unwrap(),
    }
}

#[test]
fn serial_driver_cases_match_the_protocol_guide() {
    let cases: Vec<Value> = serde_json::from_str(include_str!(
        "../../../protocol/guides/transport-cases.json"
    ))
    .unwrap();
    for case in cases {
        let mut adapter = Ledger::new([8; 32], 4, key()).unwrap();
        let mut sent = 0;
        for raw in case["events"].as_array().unwrap() {
            let event = raw.as_str().unwrap();
            match event {
                "dispatch" => {
                    if adapter.begin(&command(sent + 1)).is_some() {
                        sent += 1;
                    }
                }
                "ack" => {} // no device write evidence
                "retire" => adapter.retire(),
                _ => {
                    let mut identity = adapter.last().unwrap().0;
                    let response = match event {
                        "unknown" => Delivery::Unknown,
                        "unwritten" => Delivery::Unwritten,
                        _ => Delivery::Written,
                    };
                    match event {
                        "old_binding" => identity.binding[31] ^= 1,
                        "old_epoch" => identity.epoch -= 1,
                        "old_generation" => identity.key.generation -= 1,
                        "old_resource" => identity.key.resource = Id::new("other").unwrap(),
                        "old_task" => identity.key.task = Id::new("other").unwrap(),
                        "old_seq" => identity.seq -= 1,
                        "unknown" | "written" | "unwritten" => {}
                        _ => panic!("{event}"),
                    }
                    let pending = adapter.pending().is_some();
                    assert_eq!(
                        adapter.record(identity, response),
                        pending && !event.starts_with("old_")
                    );
                }
            }
        }
        let report = match adapter.last() {
            None => "none",
            Some((_, None)) => "pending",
            Some((_, Some(Delivery::Unknown))) => "unknown",
            Some((_, Some(Delivery::Written))) => "written",
            Some((_, Some(Delivery::Unwritten))) => "unwritten",
        };
        assert_eq!(
            json!([
                sent,
                adapter.pending().map_or(0, |t| t.seq),
                adapter.retired(),
                report
            ]),
            case["expected"],
            "{}",
            case["id"]
        );
    }
}

#[test]
fn no_retry_by_relabeling_an_old_call() {
    let mut adapter = Ledger::new([7; 32], 1, key()).unwrap();
    let mut bad = command(1);
    bad.key.generation += 1;
    assert!(adapter.begin(&bad).is_none());
    assert!(adapter.begin(&command(0)).is_none());
    let first = adapter.begin(&command(1)).unwrap();
    assert!(adapter.record(first, Delivery::Written));
    assert!(adapter.begin(&command(1)).is_none());
    let second = adapter.begin(&command(4)).unwrap();
    assert!(adapter.record(second, Delivery::Unknown));
    assert!(!adapter.record(second, Delivery::Unknown));
    assert!(!adapter.record(first, Delivery::Written));
    assert_eq!(adapter.pending(), Some(second));
    assert!(adapter.record(second, Delivery::Unwritten));
    assert!(adapter.begin(&command(5)).is_none());
}

#[test]
fn empty_actuation_and_invalid_epoch_do_not_start_calls() {
    assert!(Ledger::new([8; 32], 0, key()).is_none());
    let mut ledger = Ledger::new([8; 32], 1, key()).unwrap();
    let mut empty = command(1);
    empty.values = Values::default();
    assert_eq!(ledger.begin(&empty), None);
    assert!(ledger.begin(&command(1)).is_some());
}
