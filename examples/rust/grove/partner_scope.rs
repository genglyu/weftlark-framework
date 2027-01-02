//! Offline replay of a local interpretation. No message from the observed peer.
use weftlark::Grade;
use weftlark_grove::empirical::{Error, Model, Outcome, Sample, Tally};

// A verified local context. Use distinct branches for other roles, sensors
// or revisions. Do not invent a peer identity when it was not observed.
#[derive(Clone, Copy, PartialEq, Eq)]
struct Context {
    peer: u32,
    role: u32,
    calibration: u32,
    local_model: u32,
    cue: u32,
}

fn main() {
    let familiar = Context {
        peer: 10,
        role: 1,
        calibration: 4,
        local_model: 2,
        cue: 12,
    };
    // A later independent observation tested each earlier prediction.
    // None means the outcome could not be seen. Keep it in the denominator.
    let history = [
        (1, Some(true)),
        (2, None),
        (3, Some(false)),
        (4, Some(true)),
    ];
    let rows = history.map(|(root, verified)| Sample {
        scope: familiar,
        root,
        outcome: match verified {
            Some(value) => Outcome::Completed { ticks: 1, value },
            None => Outcome::Unknown,
        },
    });
    let model = Model::fit(familiar, 1..=4, rows).unwrap();
    let score = |_: u64, matched: &bool| if *matched { Grade::Pass } else { Grade::Fail };
    let prior = model.estimate(&familiar, score).unwrap();
    assert_eq!(
        prior,
        Tally {
            passed: 2,
            failed: 1,
            unknown: 1
        }
    );
    for changed in [
        Context {
            peer: 20,
            ..familiar
        },
        Context {
            role: 2,
            ..familiar
        },
        Context {
            calibration: 5,
            ..familiar
        },
        Context {
            local_model: 3,
            ..familiar
        },
        Context {
            cue: 13,
            ..familiar
        },
    ] {
        assert_eq!(model.estimate(&changed, score), Err(Error::DifferentScope));
    }
    println!("past prediction checks {prior:?}, five changed contexts excluded");
}
