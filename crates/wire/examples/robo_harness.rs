//! Synthetic diagnostic job. The archived model answer is data, never executed.
#![forbid(unsafe_code)]

use serde_json::{Value, json};
use weftlark_wire::harness::{Assessment, Next, Task};
use weftlark_wire::lock::{hash, hex, manifest_id};
use weftlark_wire::parse;

const BRIEF: &str = include_str!("../../../examples/harness/TASK.md");
const REPLY: &[u8] = include_bytes!("../../../examples/harness/proposal.json");
const HOLDOUT: &str = include_str!("../../../examples/harness/holdout.json");

fn pin(text: &str) -> String {
    hex(&hash(text.as_bytes()))
}

fn score(k: i64, truth: i64, targets: &[Value], percent: i64) -> usize {
    targets
        .iter()
        .filter(|t| {
            let goal = t.as_i64().unwrap() * 10_000;
            let u = (25..=180).min_by_key(|u| (k * u * u - goal).abs()).unwrap();
            (truth * u * u - goal).abs() * 100 <= percent * goal
        })
        .count()
}

fn main() -> Result<(), &'static str> {
    // Synthetic digest stand-ins. A deployment uses a verified catalog origin,
    // recipient selection and unexpired independent records, never worker claims.
    let origin = hash(b"cart.A/selected/road.7");
    let snapshot = json!({
        "origin":hex(&origin), "parent":pin("cart.B/selection.42"),
        "context":pin("cart.B/adapter.1/calibration.3"), "epoch":pin("simulation/road.7/9"),
        "mapping":pin("v1/cm_s/kg/K_mm/uncertainty.9"),
        "evidence":pin(BRIEF),
        "rules":{"speed":["capacity",25,180],"load":["domain",0,20],"k":["fit",380,420,330,470]},
        "facts":{"speed":[20,200],"load":[9,11],"k":[433,438]},
        "rehearsal":"skipped","trial":"fail"
    });
    let assessment = Assessment::check(&snapshot, origin)?;
    assert_eq!(assessment.conditions()["k"], Next::Fit);
    assert_eq!(assessment.next(), Next::Review);
    let job = assessment.open(Task {
        nonce: "review.9",
        issued_ns: 1_000,
        until_ns: 5_000,
        part: "model",
        format: "braking.v1",
        instructions: BRIEF,
        inputs: manifest_id(&json!({})),
    })?;

    // Replay one isolated author's answer, packaged by the adapter. Only the
    // brief was supplied to the author. Times are synthetic receiver ticks.
    let proposal = json!({
        "authoring":"1", "offer":hex(&manifest_id(job.offer())), "format":"braking.v1",
        "payload":hex(&hash(REPLY)), "tools":{}, "knowledge":{}
    });
    let checked = job.inspect(&mut proposal.to_string().into_bytes(), &[REPLY])?;
    let current = Assessment::check(&snapshot, origin)?;
    let id = checked.finish(Some(&current), 4_000)?;

    // The local decoder only accepts a bounded integer. Evaluate both contexts
    // even when the new target looks solved.
    let reply = parse::parse(&mut REPLY.to_vec()).ok_or("invalid_model")?;
    let k = reply["k_milli"]
        .as_i64()
        .filter(|k| (433..=438).contains(k))
        .ok_or("invalid_model")?;
    if reply != json!({"k_milli":k}) {
        return Err("invalid_model");
    }
    let holdout: Value = serde_json::from_str(HOLDOUT).unwrap();
    let targets = holdout["targets_mm"].as_array().unwrap();
    let original = holdout["original"].as_i64().unwrap();
    let percent = holdout["tolerance_percent"].as_i64().unwrap();
    let compare = |name: &str| {
        let truth = holdout[name].as_i64().unwrap();
        json!({"previous":score(original,truth,targets,percent),
               "candidate":score(k,truth,targets,percent), "total":targets.len()})
    };
    println!(
        "{}",
        json!({"proposal":hex(&id), "k_milli":k,
                           "original":compare("original"), "changed":compare("changed")})
    );
    Ok(())
}
