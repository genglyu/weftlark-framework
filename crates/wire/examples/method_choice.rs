//! Two domains, one scalar question per Forecast 1 branch. All timing
//! and coverage assumptions are synthetic. No execution input is generated.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use weftlark::rehearsal::{Coverage, Event, Method, Prediction, Question, Review, Step};
use weftlark::residual::Band;
use weftlark::{Digest, Grade};
use weftlark_wire::forecast;
use weftlark_wire::lock::{hash, hex, manifest_id};

const MS: u64 = 1_000_000;
const COST: [u64; 2] = [MS, 4 * MS];
const URDF: &[u8] = include_bytes!("../../../examples/methods/slide.urdf");
// Cached +X extent of the unrotated collision box. The independent offline
// reader recomputes it from the pinned geometry, never from the visible mesh.
const LENGTH: i32 = 100;

#[derive(Clone, Copy)]
enum Problem {
    // The actual tool length is hidden. The optional gauge reading was
    // acquired independently before this immutable snapshot was issued.
    Slide {
        free_mm: i32,
        gauge_mm: Option<i32>,
        covered: bool,
    },
    Queue {
        jobs_ms: [i32; 3],
        limit_ms: i32,
    },
}

impl Problem {
    fn snapshot(self) -> Value {
        match self {
            Self::Slide {
                free_mm,
                gauge_mm,
                covered,
            } => json!({
                "free_mm":free_mm,"gauge_mm":gauge_mm,"nominal_mm":LENGTH,"covered":covered,
                "urdf":hex(&hash(URDF))
            }),
            Self::Queue { jobs_ms, limit_ms } => json!({"jobs_ms":jobs_ms,"limit_ms":limit_ms}),
        }
    }

    fn allowed(self) -> Band {
        Band {
            low: 0,
            high: match self {
                Self::Slide { .. } => i32::MAX,
                Self::Queue { limit_ms, .. } => limit_ms,
            },
        }
    }

    fn methods(self) -> [(&'static str, Option<u32>); 2] {
        match self {
            Self::Slide {
                covered, gauge_mm, ..
            } => [
                ("nominal", covered.then_some(4)),
                ("gauge", gauge_mm.map(|_| 1)),
            ],
            Self::Queue { .. } => [("count", Some(0)), ("sum", Some(0))],
        }
    }

    // Pre-existing evidence cannot be hidden just because an inexpensive
    // estimate would allow early stopping. Reopen the question if invalid.
    fn consistent(self) -> bool {
        match self {
            Self::Slide {
                free_mm,
                gauge_mm,
                covered,
            } => {
                free_mm >= 0
                    && gauge_mm.is_none_or(|n| n > 0 && (!covered || n.abs_diff(LENGTH) <= 5))
            }
            Self::Queue { jobs_ms, .. } => jobs_ms.iter().all(|n| (2..=8).contains(n)),
        }
    }

    fn predict(self, method: &str) -> Band {
        let point = |n| Band { low: n, high: n };
        match (self, method) {
            (Self::Slide { free_mm, .. }, "nominal") => point(free_mm - LENGTH),
            (
                Self::Slide {
                    free_mm,
                    gauge_mm: Some(length),
                    ..
                },
                "gauge",
            ) => point(free_mm - length),
            (Self::Queue { jobs_ms, .. }, "count") => {
                let n = jobs_ms.len() as i32;
                Band {
                    low: 2 * n,
                    high: 8 * n,
                }
            }
            (Self::Queue { jobs_ms, .. }, "sum") => point(jobs_ms.into_iter().sum()),
            _ => unreachable!("only installed methods can be selected"),
        }
    }
}

fn digest(value: &Value) -> String {
    hex(&manifest_id(value))
}

fn play(p: Problem, until_ms: u64, revised: bool) -> Value {
    if !(1..=weftlark::MAX_TIME / MS).contains(&until_ms)
        || matches!(p, Problem::Queue {limit_ms, ..} if limit_ms < 0)
    {
        return json!({"error":"invalid_question"});
    }
    let snapshot = p.snapshot();
    let accept = p.allowed();
    let label = match p {
        Problem::Slide { .. } => "slide_clearance_mm",
        Problem::Queue { .. } => "serial_finish_ms",
    };
    let assumptions = match p {
        Problem::Slide { .. } => "rigid_monotone_fixed_tool_v1",
        Problem::Queue { .. } => "serial_no_arrivals_service_2_to_8_v1",
    };
    let domain = manifest_id(&json!([label, assumptions]));
    let order = p.methods();
    // The revision changes only the method order/selection. Keep the
    // coarse option if the precise method is unavailable or already late.
    let fine_fits = order[1].1.is_some() && COST[1] + MS < until_ms * MS;
    let both_fit = COST[0] + COST[1] + MS < until_ms * MS;
    let direct = revised && fine_fits && (!both_fit || matches!(p, Problem::Queue { .. }));
    let first = usize::from(direct);
    let spec = [0, 1].map(|i| {
        json!({
            "algorithm":order[i].0, "revision":1, "domain":hex(&domain),
            "radius":order[i].1, "cost_ns":COST[i].to_string()
        })
    });
    let methods = [0, 1].map(|i| Method {
        id: manifest_id(&spec[i]),
        coverage: order[i].1.map(|radius| Coverage {
            domain,
            radius,
            cost_ns: COST[i],
        }),
    });
    let recipe = json!({
        "methods":&spec[first..],"accept":[accept.low,accept.high],"reserve_ns":MS.to_string(),
        "selector":if revised {"preserve_fallback_v2"} else {"coarse_first_v1"},
        "rule":"first_single_enclosing_bound_v1",
    });
    let binding = json!({"world":"simulation","profile":assumptions,"version":1});
    let query = json!({
        "forecast":"1","pin":digest(&binding),"run":"offline","task":label,"generation":1,
        "request":0,"goal":"in_range","snapshot":digest(&snapshot),"method":digest(&recipe),
        "issued_ns":"0","until_ns":(until_ms*MS).to_string(),
        "jobs":[{"branch":"check","candidate":"candidate","condition":assumptions}]
    });
    let key = digest(&query);
    let job: Digest = manifest_id(&json!({"query":key,"branch":"check"}));
    let question = Question {
        job,
        domain,
        accept,
        issued_ns: 0,
        until_ns: until_ms * MS,
        reserve_ns: MS,
    };
    let mut review = Review::new(question, &methods[first..]).unwrap();
    let current = p.consistent().then_some(job);
    let mut now = 0;
    let mut attempts = vec![];
    let mut records = vec![];
    let mut skipped = vec![];
    let mut note = |method: Digest, reason| {
        skipped.push(json!({"method":hex(&method),"reason":format!("{reason:?}")}));
    };
    let mut step = review.advance_with(now, current, Event::Poll, &mut note);
    while let Step::Try(ticket) = step {
        let i = methods.iter().position(|m| m.id == ticket.method).unwrap();
        let method = order[i].0;
        attempts.push(method);
        let band = p.predict(method);
        now += COST[i];
        let trace = json!({
            "job":hex(&job),"method":hex(&ticket.method),
            "started_ns":ticket.started_ns.to_string(),"received_ns":now.to_string(),
            "band":[band.low,band.high],
        });
        let reply = Prediction {
            band,
            trace: manifest_id(&trace),
        };
        records.push(trace);
        step = review.advance_with(now, current, Event::Reply(ticket, Some(reply)), &mut note);
    }
    let Step::Done { grade, reason } = step else {
        unreachable!()
    };
    let grade = match grade {
        Grade::Pass => "pass",
        Grade::Fail => "fail",
        Grade::Unknown => "unknown",
    };
    let trace =
        json!({"job":hex(&job),"records":records,"skipped":skipped,"reason":format!("{reason:?}")});
    let packet = json!({
        "query":query,"current":current.map(|_| &key),"now_ns":now.to_string(),
        "reply":{"forecast":"1","query":key,"choice":(grade=="pass").then_some("candidate"),
          "predictions":[{"branch":"check","grade":grade,"trace":digest(&trace)}]}
    });
    let review = match forecast::check(&packet) {
        Ok(d) => json!({"stage":d.stage,"hint":d.hint,"error":null}),
        Err(e) => json!({"stage":null,"hint":null,"error":e}),
    };
    json!({"snapshot":snapshot,"binding":binding,"recipe":recipe,"attempts":attempts,
        "grade":grade,"trace":trace,"packet":packet,"review":review})
}

fn main() {
    let slide = |free_mm, gauge_mm| Problem::Slide {
        free_mm,
        gauge_mm,
        covered: true,
    };
    let (mut grid, mut revised) = (false, false);
    for flag in std::env::args().skip(1) {
        match flag.as_str() {
            "--grid" if !grid => grid = true,
            "--revised" if !revised => revised = true,
            _ => {
                eprintln!("usage: method_choice [--grid] [--revised]");
                std::process::exit(2);
            }
        }
    }
    if grid {
        for free in 92..=108 {
            for gauge in 95..=105 {
                println!("{}", play(slide(free, Some(gauge)), 7, revised));
            }
        }
        for jobs_ms in [[2, 2, 2], [2, 5, 8], [8, 8, 8]] {
            for limit_ms in 5..=25 {
                println!("{}", play(Problem::Queue { jobs_ms, limit_ms }, 7, revised));
            }
        }
        return;
    }
    for (problem, deadline) in [
        (slide(106, Some(100)), 7),
        (slide(102, Some(104)), 7),
        (slide(102, Some(102)), 7),
        (slide(102, Some(104)), 6),
        (slide(106, Some(111)), 7),
        (
            Problem::Slide {
                free_mm: 106,
                gauge_mm: None,
                covered: false,
            },
            7,
        ),
        (
            Problem::Queue {
                jobs_ms: [2, 5, 8],
                limit_ms: 16,
            },
            7,
        ),
    ] {
        println!("{}", play(problem, deadline, revised));
    }
}
