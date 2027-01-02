//! Optional offline export. No JSON, filesystem or model queries in callbacks.
#![forbid(unsafe_code)]

use example_feedback::{Case, control_source, run};
use serde_json::{Value, json};
use std::{
    env, fs,
    io::{self, Write},
    path::PathBuf,
};
use weftlark_supervision::Sources;
use weftlark_wire::{Names, audit::Journal};

fn roots(s: Sources) -> Value {
    json!({"sensor":s.sensor.as_str(), "calibration":s.calibration.as_str(),
           "other_roots":s.other_roots.map(|r| r.iter().map(|x| x.as_str()).collect::<Vec<_>>())})
}

fn main() -> io::Result<()> {
    let [dir]: [PathBuf; 1] = env::args_os()
        .skip(1)
        .map(PathBuf::from)
        .collect::<Vec<_>>()
        .try_into()
        .map_err(|_| io::Error::other("expected one new output directory"))?;
    fs::create_dir(&dir)?;
    for case in Case::ALL {
        let name = case.name();
        let names = Names::default();
        let mut journal = Journal::new(&names, 128);
        let report =
            run(case, &mut journal).map_err(|e| io::Error::other(format!("{name} {e:?}")))?;
        let trace = journal
            .export()
            .map_err(|e| io::Error::other(format!("{name} {e:?}")))?;
        let mut events = fs::File::create_new(dir.join(format!("{name}.events.jsonl")))?;
        let mut replies = fs::File::create_new(dir.join(format!("{name}.replies.jsonl")))?;
        for (input, reply) in &trace {
            writeln!(events, "{input}")?;
            writeln!(replies, "{reply}")?;
        }
        let position = report.inspection.position.map(|reading| {
            let c = reading.claim;
            json!({
                "resource":c.key.resource.as_str(),"task":c.key.task.as_str(),"generation":c.key.generation,
                "proof":c.proof,"clock":c.stamp.clock.as_str(),"context":c.stamp.context.as_str(),
                "sampled_ns":c.stamp.sampled_ns.to_string(),"error_ns":c.stamp.error_ns.to_string(),
                "subject":c.subject.as_str(),"quantity":c.quantity.as_str(),"unit":c.unit.as_str(),
                "goal":c.goal.as_str(),"criterion":c.criterion.as_str(),"capture":reading.capture.as_str(),
                "sources":roots(reading.sources),"value":reading.value
            })
        });
        let motion = report
            .motion
            .iter()
            .map(|m| json!({"seq":m.seq,"end_ns":m.end_ns.to_string(),"mm":m.mm}))
            .collect::<Vec<_>>();
        let domain = json!({
            "world":"simulation", "case":name, "control":roots(control_source()),
            "position":position, "motion":motion, "dropped":journal.dropped(),
            "events":trace.len(), "gap":report.inspection.gap.map(|g| format!("{g:?}"))
        });
        let file = fs::File::create_new(dir.join(format!("{name}.domain.json")))?;
        serde_json::to_writer_pretty(file, &domain)?;
    }
    // A directory without this marker may be a partial export.
    fs::File::create_new(dir.join("complete"))?;
    Ok(())
}
