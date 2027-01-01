//! 枝境 · 衔枝归巢. A finite, original strategy world. Everything here is simulated.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use weftlark_grove::{Agenda, Catalog, Limits, Stamp, World};
use weftlark_wire::forecast;
use weftlark_wire::lock::{hash, hex, manifest_id};

const N: usize = 8;
const PLANS: [&str; 3] = ["local", "queue", "reserve"];
const LIMITS: Limits = Limits {
    through: 8,
    events: 2 * N,
    pending: N,
};

#[derive(Clone, Copy)]
struct Weather {
    wave: u64,
    window: u64,
    gust: usize,
}

#[derive(Default, Copy, Clone)]
struct Twig {
    arrival: u64,
    due: u64,
    finished: u64,
    shared: bool,
    kept: bool,
}

enum Event {
    Arrive(usize),
    Inspect(usize),
}

struct Roost {
    scene: Weather,
    slots: Vec<u64>,
    twigs: [Twig; N],
    inspected: usize,
}

impl Roost {
    fn new(scene: &Weather, capacity: usize) -> Self {
        Self {
            scene: *scene,
            slots: vec![1; capacity],
            twigs: [Twig::default(); N],
            inspected: 0,
        }
    }

    fn seat(&self, now: u64) -> (usize, u64) {
        let (i, &free) = self
            .slots
            .iter()
            .enumerate()
            .min_by_key(|(_, t)| *t)
            .unwrap();
        (i, free.max(now))
    }
}

impl World for Roost {
    type Event = Event;
    type View = bool; // Will the next shared slot meet my deadline?
    type Action = bool; // Reserve it, or weave alone.
    type Output = [Twig; N];

    fn start(&mut self, q: &mut Agenda<Event>) {
        for i in 0..N {
            let arrival = 1 + i as u64 / self.scene.wave * self.scene.wave;
            q.at(arrival, 0, Event::Arrive(i));
        }
    }

    fn observe(&self, at: Stamp, e: &Event) -> Option<bool> {
        match e {
            Event::Arrive(_) => Some(self.seat(at.tick).1 < at.tick + self.scene.window),
            Event::Inspect(_) => None,
        }
    }

    fn step(&mut self, e: Event, action: Option<bool>, q: &mut Agenda<Event>) -> Option<[Twig; N]> {
        match e {
            Event::Arrive(i) => {
                let arrival = q.tick();
                let shared = action?;
                let finished = if shared {
                    let (seat, t) = self.seat(arrival);
                    self.slots[seat] = t + 1;
                    t
                } else {
                    arrival
                };
                self.twigs[i] = Twig {
                    arrival,
                    due: arrival + self.scene.window - 1,
                    finished,
                    shared,
                    kept: false,
                };
                q.at(finished, 1, Event::Inspect(i));
            }
            Event::Inspect(i) => {
                let twig = &mut self.twigs[i];
                let sheltered = twig.shared || !(i + self.scene.gust).is_multiple_of(4);
                twig.kept = sheltered && q.tick() <= twig.due;
                self.inspected += 1;
                if self.inspected == N {
                    return Some(self.twigs);
                }
            }
        }
        None
    }
}

type Worlds = Catalog<Weather, bool, bool, [Twig; N]>;

fn digest(v: &Value) -> String {
    hex(&manifest_id(v))
}

fn compare(worlds: &Worlds, capacity: usize, wave: u64, window: u64) -> Value {
    let revision = format!("roost.{capacity}");
    let run_id = format!("{revision}.{wave}.{window}");
    let snapshot = json!({"wave":wave,"window":window,"capacity":capacity, "birds":N});
    let binding = json!({"world":"simulation","run":run_id,"clock":"fixture.ns",
        "revision":revision,"resource":"weaving","context":digest(&snapshot)});
    let recipe = json!({"revision":revision,"winds":[0,1,2,3],"ordered":PLANS,
        "selector":"first_pass_all","events":LIMITS.events,"pending":LIMITS.pending,
        "through":LIMITS.through,"stop":"unknown",
        "engine":hex(&hash(include_bytes!("../../../../crates/grove/src/lib.rs"))),
        "rules":hex(&hash(include_bytes!("main.rs")))});
    let mut jobs = vec![];
    let mut traces = vec![];
    for plan in PLANS {
        for gust in 0..4 {
            let input = Weather { wave, window, gust };
            let branch = format!("{run_id}.{plan}.{gust}");
            jobs.push(json!({"branch":branch,"candidate":plan,"condition":format!("wind.{gust}")}));
            let run = worlds
                .run(&revision, &input, LIMITS, |timely| match plan {
                    "local" => false,
                    "queue" => true,
                    "reserve" => timely,
                    _ => unreachable!(),
                })
                .expect("registered world");
            let stamps: Vec<_> = run
                .trace
                .iter()
                .map(|s| (s.tick, s.phase, s.serial))
                .collect();
            let (score, twigs, stop) = match run.outcome {
                Ok(out) => {
                    let n = out.iter().filter(|t| t.kept).count();
                    let twigs = out.map(|t| (t.arrival, t.due, t.finished, t.shared, t.kept));
                    (Some(n), Some(twigs), None)
                }
                Err(e) => (None, None, Some(format!("{e:?}"))),
            };
            traces.push(
                json!({"branch":branch,"stamps":stamps,"decisions":run.decisions,
                "score":score,"twigs":twigs,"stop":stop}),
            );
        }
    }
    let mut decisions = vec![];
    for target in [6, 7, 8] {
        // Each goal gets its own question. The physical branch traces are reused as
        // archived predictions on the same snapshot. The goal is invisible to policies.
        let query = json!({"forecast":"1","pin":digest(&binding),"run":run_id,
            "task":"roost","generation":target,"request":0,"goal":format!("keep.{target}"),
            "snapshot":digest(&snapshot),"method":digest(&recipe),"issued_ns":"0","until_ns":"100",
            "jobs":jobs});
        let key = digest(&query);
        let predictions: Vec<_> = traces
            .iter()
            .map(|t| {
                let grade = match t["score"].as_u64() {
                    Some(n) if n >= target => "pass",
                    Some(_) => "fail",
                    None => "unknown",
                };
                json!({"branch":t["branch"],"grade":grade,"trace":digest(t)})
            })
            .collect();
        let choice = PLANS
            .iter()
            .zip(predictions.as_chunks::<4>().0)
            .find(|(_, winds)| winds.iter().all(|r| r["grade"] == "pass"))
            .map(|(plan, _)| *plan);
        let packet = json!({"query":query,"current":key,"now_ns":"1",
            "reply":{"forecast":"1","query":key,"choice":choice,"predictions":predictions}});
        let d = forecast::check(&packet).expect("valid Forecast 1");
        decisions
            .push(json!({"packet":packet,"review":{"stage":d.stage,"hint":d.hint,"error":null}}));
    }
    json!({"snapshot":snapshot,"binding":binding,"method":recipe,"traces":traces,"decisions":decisions})
}

fn main() {
    let mut worlds = Worlds::default();
    assert!(worlds.register("roost.1", |s| Roost::new(s, 1)));
    assert!(worlds.register("roost.2", |s| Roost::new(s, 2)));
    let flag = std::env::args().nth(1).unwrap_or_default();
    if std::env::args().len() > 2 || !matches!(flag.as_str(), "" | "--records" | "--html") {
        eprintln!("usage: roost [--records | --html]");
        std::process::exit(2);
    }
    let mut scenes = vec![];
    for capacity in [1, 2] {
        for wave in [1, 2, 4, 8] {
            for window in 1..=8 {
                let row = compare(&worlds, capacity, wave, window);
                if flag == "--records" {
                    println!("{row}");
                    continue;
                }
                // Send only the replay to the page. Decisions, scores and events
                // were produced above. Missing runs remain inconclusive.
                let views: Vec<_> = row["traces"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|t| json!([t["score"], t["twigs"]]))
                    .collect();
                let hints: Vec<_> = row["decisions"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|d| &d["review"]["hint"])
                    .collect();
                scenes.push(json!({"wave":wave,"window":window,"capacity":capacity,"views":views,"hints":hints}));
            }
        }
    }
    if flag == "--html" {
        print!(
            "{}",
            include_str!("scene.html").replace("__SCENES__", &json!(scenes).to_string())
        );
    } else if flag.is_empty() {
        let s = scenes
            .iter()
            .find(|s| s["wave"] == 4 && s["window"] == 2 && s["capacity"] == 1)
            .unwrap();
        println!("衔枝归巢 · 四只一批，两拍期限，一个编巢位");
        for (p, rows) in PLANS
            .iter()
            .zip(s["views"].as_array().unwrap().as_chunks::<4>().0)
        {
            let scores: Vec<_> = rows.iter().map(|r| &r[0]).collect();
            println!("{p}  {}", json!(scores));
        }
        println!("每种风向都至少留下 6、7、8 根的建议依次为 {}", s["hints"]);
    }
}
