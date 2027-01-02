//! Reproduce the paired synthetic study without a model service or a device.
#![forbid(unsafe_code)]
mod a;
mod api;
mod audit;
mod b;
mod layout;
mod plant;
mod projection;
mod score;
mod trial;

use api::*;
use audit::Audit;
use layout::*;
use plant::*;
use score::{Counts, Truth};
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{self, BufWriter, Write};
use std::path::Path;
use trial::{Trial, run};

const KEY: &str = "map,budget,scene,robot,round,seq,site,target,mode";

struct Logs {
    train: BufWriter<File>,
    messages: BufWriter<File>,
    runs: BufWriter<File>,
    follow: BufWriter<File>,
    decisions: BufWriter<File>,
}

impl Logs {
    fn new(path: &Path) -> io::Result<Self> {
        fs::create_dir(path)?;
        let open = |name: &str, header: &str| -> io::Result<_> {
            let mut out = BufWriter::new(File::create_new(path.join(name))?);
            writeln!(out, "{header}")?;
            Ok(out)
        };
        let header = format!("{KEY},ops,answer");
        Ok(Self {
            train: open("train.csv", &header)?,
            messages: open("messages.csv", "map,budget,bytes")?,
            runs: open("runs.csv", &header)?,
            follow: open("follow.csv", &header)?,
            decisions: open(
                "decisions.csv",
                &format!("{KEY},prefix,offer,inserted,gain,deferred"),
            )?,
        })
    }

    fn trial(&mut self, key: &str, mode: &str, trial: &Trial) -> io::Result<()> {
        let row = format!("{key},{mode},{},{}", trial.ops, trial.answer);
        if MODES.contains(&mode) {
            writeln!(self.runs, "{row}")?;
        }
        if matches!(mode, "shared" | "once" | "defer") {
            writeln!(self.follow, "{row}")?;
            let d = &trial.decision;
            let prefix = d.prefix.map_or(-1, |p| p as i32);
            let offer = d.offer.map_or(-1, i32::from);
            writeln!(
                self.decisions,
                "{key},{mode},{prefix},{offer},{},{},{}",
                d.inserted as u8, d.gain as u8, d.deferred as u8
            )?;
        }
        Ok(())
    }

    fn finish(self) -> io::Result<()> {
        for mut f in [
            self.train,
            self.messages,
            self.runs,
            self.follow,
            self.decisions,
        ] {
            f.flush()?;
        }
        Ok(())
    }
}

struct Lesson {
    message: Vec<u8>,
    seen: [bool; SITES],
    bill: usize,
}

fn teach<S: Strategy>(
    seed: u64,
    m: usize,
    field: &[Cell; SITES],
    b: u8,
    logs: &mut Option<Logs>,
) -> io::Result<Lesson> {
    let mut teacher = S::default();
    let mut seen = [false; SITES];
    let mut bill = 0;
    for (pos, (site, target)) in orders(seed, m, None, 6).into_iter().enumerate() {
        let case = observe(field[site], site, target, 0, 0, b);
        let trial = run(&mut teacher, case, "mentor", true, None);
        seen[site] |= trial.done;
        bill += trial.bill;
        if let Some(log) = logs {
            writeln!(
                log.train,
                "{m},{b},train,0,{},{},{site},{target},mentor,{},{}",
                pos / SITES,
                pos % SITES,
                trial.ops,
                trial.answer
            )?;
        }
    }
    let message = teacher.send();
    assert!(message.len() <= MESSAGE_BYTES);
    if let Some(log) = logs {
        write!(log.messages, "{m},{b},")?;
        for byte in &message {
            write!(log.messages, "{byte:02x}")?;
        }
        writeln!(log.messages)?;
    }
    Ok(Lesson {
        message,
        seen,
        bill,
    })
}

fn receive<S: Strategy>(message: &[u8]) -> S {
    let mut agent = S::default();
    if !message.is_empty() {
        agent.receive(message);
    }
    agent
}

fn replay<S: Strategy>(seed: u64, name: &str, mut logs: Option<Logs>) -> io::Result<()> {
    let mut costs = BTreeMap::new();
    let mut counts = BTreeMap::new();
    for m in 0..MAPS {
        let map = field(seed ^ m as u64);
        let mut lessons = BTreeMap::new();
        for b in BUDGETS {
            let lesson = teach::<S>(seed, m, &map, b, &mut logs)?;
            let (training, delivery) = costs.entry(b).or_insert((0, 0));
            *training += lesson.bill;
            *delivery += 3 * lesson.message.len().div_ceil(32);
            lessons.insert(b, lesson);
        }
        for b in BUDGETS {
            for scene in SCENES {
                let lesson = &lessons[&mentor_budget(b, scene)];
                let payload = &lesson.message;
                for j in 0..3 {
                    let mut solo = S::default();
                    let mut shared = receive::<S>(payload);
                    let mut once = receive::<S>(payload);
                    let mut defer = receive::<S>(payload);
                    let mut monitors = [Audit::new(j, 0), Audit::new(j, 0), Audit::new(j, 1)];
                    for (pos, (site, target)) in orders(seed, m, Some(j), 8).into_iter().enumerate()
                    {
                        let (r, q) = (pos / SITES, pos % SITES);
                        let case = scene_case(map[site], site, target, b, scene, r);
                        let truth = Truth::new(case, observe(map[site], site, target, 0, 0, b));
                        let mut independent = None;
                        let mut original = None;
                        for mode in MODES.into_iter().chain(["once", "defer"]) {
                            let mut temp;
                            let (agent, audit) = match mode {
                                "solo" => (&mut solo, None),
                                "shared" => (&mut shared, Some(&mut monitors[0])),
                                "once" => (&mut once, Some(&mut monitors[1])),
                                "defer" => (&mut defer, Some(&mut monitors[2])),
                                _ => {
                                    temp = receive(if mode == "frozen" { payload } else { &[] });
                                    (&mut temp, None)
                                }
                            };
                            let trial = run(agent, case, mode, lesson.seen[site], audit);
                            if mode == "solo" {
                                independent = Some(trial.done);
                            }
                            if mode == "shared" {
                                original = Some(trial.done);
                            }
                            let baseline = match mode {
                                "once" | "defer" => original.expect("shared must precede audit"),
                                "shared" => independent.expect("solo must precede shared"),
                                _ => trial.done,
                            };
                            counts
                                .entry((b, scene, mode))
                                .or_insert_with(Counts::default)
                                .add(&truth, &trial, r, baseline);
                            if let Some(log) = &mut logs {
                                log.trial(
                                    &format!("{m},{b},{scene},{j},{r},{q},{site},{target}"),
                                    mode,
                                    &trial,
                                )?;
                            }
                        }
                    }
                }
            }
        }
    }
    if let Some(log) = logs {
        log.finish()?;
    }
    for ((b, scene, mode), total) in counts {
        let (mentor, tx) = costs[&mentor_budget(b, scene)];
        let (mentor, tx) = match mode {
            "solo" => (mentor, 0),
            "stale" => (mentor, 3 * MAPS),
            "cold" | "scan" | "spend" | "lazy" => (0, 0),
            _ => (mentor, tx),
        };
        total.print(&format!("{name},{b},{scene},{mode}"), mentor, tx);
    }
    Ok(())
}

fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let args: Vec<_> = args.iter().map(String::as_str).collect();
    let (seed, args) = match args.as_slice() {
        ["--replicate", rest @ ..] => (REPLICATE, rest),
        other => (SEED, other),
    };
    let output = match args {
        ["--check"] => return projection::check(),
        ["--practice"] => {
            practice();
            return Ok(());
        }
        [] => None,
        ["--export", dir] => {
            fs::create_dir(dir)?;
            Some(Path::new(dir))
        }
        _ => {
            return Err(io::Error::other(
                "use --practice, --check or [--replicate] [--export NEW_DIRECTORY]",
            ));
        }
    };
    println!(
        "candidate,budget,scene,mode,n,possible,insufficient,expensive,success,early,spent,restored,recovered,gained,lost,inserted,deferred,first,last,work,mentor,tx,total,choose,extra_calls"
    );
    let logs = |s: &str| output.map(|p| Logs::new(&p.join(s))).transpose();
    replay::<a::Agent>(seed, "a", logs("a")?)?;
    replay::<b::Agent>(seed, "b", logs("b")?)
}
