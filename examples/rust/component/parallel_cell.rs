//! Logical time and simulated measurements. No device or network access.
use std::sync::mpsc;
use std::time::{Duration, Instant};
use weftlark::{Grade, Id, World};
use weftlark_component::composition::{Contract, Entry, Node, Report, State};
use weftlark_component::parallel::{Basis, Completion, Job, Kind, Pool, Rejected};

// Small aliases stand for independently verified bindings in this fixture.
fn contract(key: u8, until_ns: u64) -> Contract {
    Contract {
        call: [key; 32],
        subject: [key; 32],
        until_ns,
    }
}

fn record(node: &mut Node, proof: u8, result: Grade, released: bool) {
    node.local(Report {
        call: node.contract().call,
        evidence: [proof; 32],
        state: State { result, released },
    })
    .unwrap();
}

// Only the offline demo waits for a particular reply. A running controller
// polls once per opportunity and continues its own supervision on None.
fn collect<T: Send + 'static>(pool: &mut Pool<T>, now: u64, basis: Basis) -> Completion<T> {
    let start = Instant::now();
    loop {
        if let Some(done) = pool.try_take(now, basis) {
            return done;
        }
        assert!(start.elapsed() < Duration::from_secs(10));
        std::thread::yield_now();
    }
}

fn main() {
    // A cell calls a robot. Only the robot knows that the arm is a separate node.
    let mut cell = Node::new(Entry::root(contract(1, 100)).unwrap(), [contract(2, 90)]).unwrap();
    let mut robot = Node::new(cell.issue([2; 32], 1).unwrap(), [contract(3, 80)]).unwrap();
    let mut arm = Node::new(robot.issue([3; 32], 2).unwrap(), []).unwrap();

    let basis = Basis {
        world: World::Simulation,
        run: Id::new("cell").unwrap(),
        generation: 1,
        binding: [9; 32],
    };
    let job = |kind, name| Job {
        basis,
        kind,
        branch: Id::new(name).unwrap(),
        until_ns: 40,
    };
    let mut forecasts = Pool::new(2).unwrap();
    let mut sensors = Pool::new(1).unwrap();
    let mut gates = Vec::new();
    for (name, speed) in [("slow", 1), ("fast", 2)] {
        // Force both replies to arrive after a newer observation, in either order.
        let (gate, resume) = mpsc::channel();
        gates.push(gate);
        forecasts
            .submit(3, job(Kind::Forecast, name), move |_| {
                resume.recv_timeout(Duration::from_secs(10)).unwrap();
                10 + 3 * speed
            })
            .unwrap();
    }
    sensors
        .submit(4, job(Kind::Sensor, "encoder"), |_| (4, 16))
        .unwrap();
    let sample = collect(&mut sensors, 5, basis).result.unwrap();
    assert_eq!(sample, (4, 16)); // capture time and observed position
    assert_eq!(forecasts.outstanding(), 2);

    // The fixture validates this sample and retires the old prediction question.
    let current = Basis {
        generation: 2,
        ..basis
    };
    for gate in gates {
        gate.send(()).unwrap();
    }
    for _ in 0..2 {
        assert_eq!(
            collect(&mut forecasts, 6, current).result,
            Err(Rejected::Obsolete)
        );
    }

    // Independent terminal findings at each level. Only direct reports cross a boundary.
    arm.stop();
    let at_target = if sample.1 == 16 {
        Grade::Pass
    } else {
        Grade::Fail
    };
    record(&mut arm, 10, at_target, false);
    robot.receive(arm.report([11; 32])).unwrap();
    robot.stop();
    record(&mut robot, 12, Grade::Pass, true); // separate fixture witness of handoff
    cell.receive(robot.report([13; 32])).unwrap();
    cell.stop();
    record(&mut cell, 14, Grade::Pass, true); // cell's independent workpiece check
    assert_eq!(
        cell.state(),
        State {
            result: Grade::Pass,
            released: false
        }
    );
    println!("two obsolete forecasts, handoff {:?}", cell.state());

    // Later the arm's own adapter proves that no work is in flight.
    record(&mut arm, 15, Grade::Unknown, true);
    robot.receive(arm.report([16; 32])).unwrap();
    cell.receive(robot.report([17; 32])).unwrap();
    assert!(cell.state().released);
    println!("after arm exit {:?}", cell.state());
}
