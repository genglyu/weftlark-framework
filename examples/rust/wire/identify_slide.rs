//! Project *audited* synthetic captures to Identification 1. This offline
//! adapter sees neither the plant, scenario labels nor task outcomes. The
//! receiver policy below is an additional retrospective check, not the scorer.
#![forbid(unsafe_code)]

use serde_json::{Value, json};
use std::io::{self, BufRead};
use weftlark_wire::harness::Assessment;
use weftlark_wire::identification::{Study, review};
use weftlark_wire::lock::{hash, hex, manifest_id};
use weftlark_wire::parse::parse;

mod support;

const PIN: &str = "a6c06cafc4786bedc11dc51d9aec4cfa91917f5c16877c853054f67c07571724";
const RULES: &[u8] = include_bytes!("../../../examples/transfer_lab/PLAN.md");
const PROBES: [[i32; 2]; 6] = [[0, 0], [90, 0], [-90, 0], [0, 90], [0, -90], [75, 75]];
const WITNESSES: [[i32; 2]; 2] = [[55, -45], [-55, 45]];
type Row = (i32, i32, Option<i32>, Option<i32>, i32);

fn pin(record: Value) -> String {
    hex(&manifest_id(&record))
}

fn plan(robot: &str) -> Result<(Assessment, Value), &'static str> {
    let method = PIN;
    let family = pin(json!([
        "home.xy.affine.v1",
        "q10000",
        "nearest.even",
        PROBES,
        WITNESSES
    ]));
    let rules = pin(json!([
        hex(&hash(RULES)),
        hex(&hash(include_bytes!("identify_slide.rs")))
    ]));
    // A fresh installation requires local identification. These are synthetic
    // context pins and logical time, not a catalog grant or a hardware clock.
    let origin = manifest_id(&json!([family, method]));
    let snapshot = json!({
        "origin":hex(&origin), "parent":pin(json!([robot,"direct"])),
        "context":pin(json!([robot,"slide.install.1"])),
        "epoch":pin(json!([robot,"sim.731947.1"])), "mapping":family,
        "evidence":pin(json!([robot,"unfitted",rules])),
        "rules":{"travel":["capacity",-100,100],"new_mount":["fit",0,0,0,1]},
        "facts":{"travel":[-100,100],"new_mount":[1,1]},
        "rehearsal":"skipped","trial":"skipped"
    });
    let assessment = Assessment::check(&snapshot, origin)?;
    let slope = json!(["body", "ratio.q10000", -20000, 20000]);
    let bias = json!(["body", "position.q10000", -1000000, 1000000]);
    let p = json!({
        "identification":"1","attempt":format!("slide.{robot}.1"),
        "assessment":hex(&assessment.id()),"family":family,"method":method,"criterion":rules,
        "issued_ns":"1","until_ns":"10","probes":6,"witnesses":2,
        "parameters":{"xu":slope,"xv":slope,"x0":bias,"yu":slope,"yv":slope,"y0":bias}
    });
    Ok((assessment, p))
}

fn predict(a: &[i32; 6], r: &Row) -> [i64; 2] {
    [0, 3].map(|i| {
        let n = i64::from(a[i]) * i64::from(r.0)
            + i64::from(a[i + 1]) * i64::from(r.1)
            + i64::from(a[i + 2]);
        (n as f64 / 10000.0).round_ties_even() as i64
    })
}

fn grade(q: [i64; 2], r: &Row) -> &'static str {
    match (r.2, r.3) {
        (Some(x), Some(y))
            if (q[0] - i64::from(x)).abs() <= 4 && (q[1] - i64::from(y)).abs() <= 4 =>
        {
            "pass"
        }
        (Some(_), Some(_)) => "fail",
        _ => "unknown",
    }
}

// For this fixture the measurement budget is 1 unit plus half a unit
// of rounding. Opposite commands bound each slope to +/-3/180. Include
// the discrepancy from that estimate and require diagonal dominance
// even with +/-0.05 uncertainty per slope. Bias tolerance is 4 units.
fn envelope(rows: &[Row; 6], a: &[i32; 6]) -> bool {
    let z = |i: usize, j: usize| i64::from(if j == 0 { rows[i].2 } else { rows[i].3 }.unwrap());
    for j in 0..2 {
        let b = 3 * j;
        if (i64::from(a[b + 2]) - z(0, j) * 10000).abs() + 15000 > 40000 {
            return false;
        }
        for k in 0..2 {
            let diff = z(2 * k + 1, j) - z(2 * k + 2, j);
            if (i64::from(a[b + k]) * 180 - diff * 10000).abs() + 30000 > 500 * 180 {
                return false;
            }
        }
        if i64::from(a[b + j]).abs() <= i64::from(a[b + 1 - j]).abs() + 1000 {
            return false;
        }
    }
    rows.iter().all(|r| grade(predict(a, r), r) == "pass")
}

fn project(data: &Value) -> Result<Value, &'static str> {
    let robot = data["robot"].as_str().ok_or("robot")?;
    let (assessment, plan) = plan(robot)?;
    let id = manifest_id(&plan);
    let study = Study::open(plan.clone(), id, &assessment, 1).map_err(|_| "plan")?;
    let rows: [Row; 6] = serde_json::from_value(data["fit"].clone()).map_err(|_| "probes")?;
    let readings = rows.iter().all(|r| r.2.is_some() && r.3.is_some());
    let design = rows.iter().zip(PROBES).all(|(r, q)| [r.0, r.1] == q);
    let identifiable = if !readings {
        "unknown"
    } else if !design {
        "fail"
    } else {
        "pass"
    };
    let mut values = data.get("params").ok_or("params")?.clone();
    let mut bound = "unknown";
    let mut coeff = None;
    if !values.is_null() {
        let object = values.as_object_mut().ok_or("values")?;
        // 'bad' is a diagnostic. Recompute agreement using the actual readings.
        let flag = object.remove("bad").ok_or("flag")?;
        let a: [i32; 6] = serde_json::from_value(json!(
            ["xu", "xv", "x0", "yu", "yv", "y0"].map(|k| &values[k])
        ))
        .map_err(|_| "coefficient")?;
        if readings && design {
            bound = if envelope(&rows, &a) && flag == 0 {
                "pass"
            } else {
                "fail"
            };
        }
        coeff = Some(a);
    }
    // (run, robot, phase, index) identifies an original capture in the
    // audited archive. Never assign fresh identities to retransmissions.
    let sample = |phase: &str, i: usize, r: &Row| pin(json!(["sim.731947.1", robot, phase, i, r]));
    let samples: Vec<_> = rows
        .iter()
        .enumerate()
        .map(|(i, r)| sample("fit", i, r))
        .collect();
    let fit = json!({"plan":hex(&id),"samples":samples,"values":values,
        "identifiable":identifiable,"envelope":bound,
        "evidence":pin(json!([samples,data["params"],design,readings,plan["criterion"]]))});
    let frozen = study.freeze(fit.clone());
    let fit_id = hex(&manifest_id(&fit));
    let witnessed: Vec<Row> =
        serde_json::from_value(data["witness"].clone()).map_err(|_| "witness")?;
    let predictions = data["predictions"].as_array().ok_or("predictions")?;
    if witnessed.len() != predictions.len() || witnessed.len() > 2 {
        return Err("count");
    }
    let mut checks = Vec::new();
    for (i, r) in witnessed.iter().enumerate() {
        if [r.0, r.1] != WITNESSES[i] {
            return Err("witness input");
        }
        let q = predict(&coeff.ok_or("missing fit")?, r);
        if predictions[i] != json!(q) {
            return Err("changed prediction");
        }
        checks.push(json!({"fit":fit_id, "sample":sample("witness",i,r), "result":grade(q,r)}));
    }
    // Preserve even contradictory historical witnesses. A live Study can
    // stop earlier if the host already rejects the joint envelope.
    let packet = json!({"plan":plan,"current":hex(&id),"now_ns":"9","fit":fit,"checks":checks});
    match frozen {
        Ok(f) => assert_eq!(
            f.finish(Some((&assessment, id)), 9, checks),
            review(&packet)
        ),
        Err(early) => assert_eq!(early.answer()["next"], review(&packet).answer()["next"]),
    }
    Ok(packet)
}

fn main() -> Result<(), &'static str> {
    support::check_source("examples/transfer_lab/discovered.py", PIN).map_err(|_| {
        "missing or changed recipe, set WEFTLARK_PYTHON_ROOT to the reviewed weftlark-python checkout"
    })?;
    for line in io::stdin().lock().split(b'\n') {
        let data = parse(&mut line.map_err(|_| "input")?).ok_or("record")?;
        println!("{}", project(&data)?);
    }
    Ok(())
}
