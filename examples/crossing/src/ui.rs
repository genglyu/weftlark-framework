//! Host-only adapter. All clients use the same branch and action validator.
use super::{Action, Lane, Lesson, Place, Sight, Strategy, Valley, Verdict};
use serde_json::{Value, json};
use weftlark_grove::Branch;
use weftlark_view::{Board, Offer, Panel, Plugin};

/// Example adapter budget in bytes per incoming action, excluding JSONL LF.
pub const MAX_INPUT: usize = 8192;

fn lane(l: Lane) -> &'static str {
    if l == Lane::North { "north" } else { "south" }
}
fn lesson(l: Lesson) -> &'static str {
    match l {
        Lesson::Clear => "clear",
        Lesson::Mist => "mist",
        Lesson::Gale => "gale",
    }
}
fn describe(a: Action) -> (&'static str, &'static str) {
    match a {
        Action::Scout => ("scout", "派侦察鸟探路"),
        Action::Pack => ("pack", "携带折叠桥"),
        Action::Go(Lane::North) => ("north", "走北岸"),
        Action::Go(Lane::South) => ("south", "走南岸"),
        Action::Repair => ("repair", "原地修桥"),
        Action::Return => ("return", "折回出发台"),
        Action::Deliver => ("deliver", "送达巢台"),
    }
}

#[derive(Clone)]
struct Step {
    actor: &'static str,
    action: Action,
    start: u64,
    end: u64,
}
fn record(step: &Step) -> Value {
    let (name, label) = describe(step.action);
    json!({"actor":step.actor,"action":name,"label":label,"start":step.start,"end":step.end})
}

/// No route truth or counterfactual results until the corresponding evidence exists.
struct Public {
    sight: Sight,
    delivered: Option<bool>,
    previous: bool,
    baseline: Option<u64>,
}

struct Observer;
impl Plugin<Public> for Observer {
    fn id(&self) -> &'static str {
        "observer"
    }
    fn render(&self, v: &Public) -> Panel {
        let s = v.sight;
        let title = match v.delivered {
            Some(true) => "按期送达",
            Some(false) => "超期送达",
            None if s.place == Place::Dock && s.open.is_none() && !s.equipped => "雾中看不清桥面",
            None if s.place == Place::Dock && s.equipped => "折叠桥已装好",
            None if s.place == Place::Dock => "可以选择路线",
            None if s.choices().contains(&Action::Deliver) => "通路已确认",
            _ => "前方栈桥断开",
        };
        let evidence = match s.open {
            Some(Lane::North) => "北岸原桥完好",
            Some(Lane::South) => "南岸原桥完好",
            None => "原桥状态未知",
        };
        let mut lines = vec![
            format!("第 {} 拍 · 最迟第 {} 拍送达", s.tick, s.lesson.deadline()),
            evidence.to_string(),
        ];
        if let Some(tick) = v.baseline {
            lines.push(format!("同起点原策略第 {tick} 拍送达"));
        }
        if v.delivered.is_none() {
            lines.push(format!(
                "原策略建议{}",
                describe(Strategy::Direct.pick(s)).1
            ));
        }
        Panel {
            title: title.into(),
            lines,
            buttons: vec![],
        }
    }
}

struct Choices;
impl Plugin<Public> for Choices {
    fn id(&self) -> &'static str {
        "choices"
    }
    fn requires(&self) -> &'static [&'static str] {
        &["observer"]
    }
    fn render(&self, v: &Public) -> Panel {
        let buttons = v
            .sight
            .choices()
            .into_iter()
            .map(|a| {
                let (name, label) = describe(a);
                (name, format!("{label} · {} 拍", v.sight.cost(a)))
            })
            .collect();
        Panel {
            title: "人工选择".into(),
            buttons,
            lines: vec![],
        }
    }
}

struct Transport;
impl Plugin<Public> for Transport {
    fn id(&self) -> &'static str {
        "transport"
    }
    fn requires(&self) -> &'static [&'static str] {
        &["observer"]
    }
    fn render(&self, v: &Public) -> Panel {
        let mut buttons = vec![];
        if v.delivered.is_none() {
            buttons.push(("step", "原策略走一步".into()));
        }
        if v.previous {
            buttons.push(("undo", "退回上个决定".into()));
        }
        buttons.extend([("reset", "同起点重来".into()), ("next", "切换起点".into())]);
        Panel {
            title: "推演".into(),
            buttons,
            lines: vec![],
        }
    }
}

struct Lessons;
impl Plugin<Public> for Lessons {
    fn id(&self) -> &'static str {
        "lessons"
    }
    fn render(&self, _: &Public) -> Panel {
        Panel {
            title: "情境".into(),
            lines: vec![],
            buttons: vec![
                ("clear", "晴谷".into()),
                ("mist", "双岔雾".into()),
                ("gale", "逆风口".into()),
            ],
        }
    }
}

struct Checkpoint {
    fork: Branch<Valley>,
    step: Step,
    parent: u64,
}

pub struct Desk {
    board: Board<Public>,
    route: Lane,
    stage: Lesson,
    game: Branch<Valley>,
    history: Vec<Checkpoint>,
    sequence: u64,
    branch: u64,
    watch: bool,
}

impl Desk {
    pub fn new(stream: &str, watch: bool) -> Option<Self> {
        let mut board = Board::new(stream)?;
        board.mount(Observer).ok()?;
        board.mount(Choices).ok()?;
        board.mount(Transport).ok()?;
        board.mount(Lessons).ok()?;
        let stage = Lesson::Mist;
        let route = Lane::South;
        Some(Self {
            board,
            route,
            stage,
            game: Valley::new(stage, route).begin(),
            history: vec![],
            sequence: 0,
            branch: 0,
            watch,
        })
    }

    fn status(&self) -> (Sight, Option<bool>) {
        match self.game.outcome() {
            Some(Ok(Verdict::Delivered { state, on_time })) => (*state, Some(*on_time)),
            None => (*self.game.pending().expect("current choice").1, None),
            _ => unreachable!("only valid finite actions reach this example"),
        }
    }

    fn offer(&self) -> Option<Offer> {
        if self.watch {
            return None;
        }
        let (s, delivered) = self.status();
        let mut names = vec!["reset", "next", "clear", "mist", "gale"];
        if !self.history.is_empty() {
            names.push("undo");
        }
        if delivered.is_none() {
            names.push("step");
            names.extend(s.choices().into_iter().map(|a| describe(a).0));
        }
        Some(Offer {
            actor: "operator".into(),
            branch: format!("b{}", self.branch),
            point: format!("p{}", self.sequence),
            since: self.sequence,
            until: self.sequence + 1,
            choices: names.into_iter().map(String::from).collect(),
        })
    }

    fn compare(&self) -> Option<(u64, Vec<Value>)> {
        let pivot = self
            .history
            .iter()
            .position(|c| c.step.actor == "human")
            .unwrap_or(0);
        let mut other = self.history.get(pivot)?.fork.clone();
        let mut log = self.history[..pivot]
            .iter()
            .map(|c| record(&c.step))
            .collect::<Vec<_>>();
        while let Some((_, &s)) = other.pending() {
            let action = Strategy::Direct.pick(s);
            other.decide(action);
            let end = other.trace().last()?.tick;
            log.push(record(&Step {
                actor: "agent",
                action,
                start: s.tick,
                end,
            }));
        }
        match other.outcome()? {
            Ok(Verdict::Delivered { state, .. }) => Some((state.tick, log)),
            _ => None,
        }
    }

    pub fn publish(&mut self) -> Value {
        self.frame(Value::Null)
    }
    fn frame(&mut self, receipt: Value) -> Value {
        let (s, delivered) = self.status();
        let comparison = delivered.and_then(|_| self.compare());
        let public = Public {
            sight: s,
            delivered,
            previous: !self.history.is_empty(),
            baseline: comparison.as_ref().map(|r| r.0),
        };
        let messages = self
            .board
            .publish(&public, self.offer())
            .expect("static panel configuration");
        let (place, side) = match s.place {
            Place::Dock => ("dock", None),
            Place::Bank(l) => ("bank", Some(lane(l))),
            Place::Nest => ("nest", None),
        };
        let history: Vec<_> = self.history.iter().map(|c| record(&c.step)).collect();
        let path = self.history.iter().rev().find_map(|c| match c.step.action {
            Action::Go(l) => Some(lane(l)),
            _ => None,
        });
        let recommended = delivered
            .is_none()
            .then(|| describe(Strategy::Direct.pick(s)).0);
        json!({"messages":messages,"receipt":receipt,"scene":{
            "lesson":lesson(self.stage),"branch":self.branch,"revision":self.sequence,
            "tick":s.tick,"due":s.lesson.deadline(),"place":place,"side":side,
            "open":s.open.map(lane),"path":path,"equipped":s.equipped,"fixed":s.fixed,
            "scouted":s.scouted,"recommended":recommended,"history":history,"delivered":delivered,
            "comparison":comparison.map(|(t,log)|json!({"tick":t,"history":log}))
        }})
    }

    pub fn receive(&mut self, input: &[u8]) -> Value {
        if input.len() > MAX_INPUT {
            return json!({"error":"TooLong"});
        }
        if self.sequence >= u64::MAX - 1 {
            self.board.revoke();
            return json!({"error":"Exhausted"});
        }
        let offer = self.offer();
        let intent = match self
            .board
            .submit(input, "operator", self.sequence, offer.as_ref())
        {
            Ok(i) => i,
            Err(e) => return json!({"error":format!("{e:?}")}),
        };
        let previous = self.branch;
        let cmd = intent.choice.as_str();
        self.sequence += 1;
        match cmd {
            "reset" | "next" | "clear" | "mist" | "gale" => {
                match cmd {
                    "clear" => self.stage = Lesson::Clear,
                    "mist" => self.stage = Lesson::Mist,
                    "gale" => self.stage = Lesson::Gale,
                    "next" => {
                        self.route = if self.route == Lane::North {
                            Lane::South
                        } else {
                            Lane::North
                        }
                    }
                    _ => {}
                }
                self.branch = self.sequence;
                self.game = Valley::new(self.stage, self.route).begin();
                self.history.clear();
            }
            "undo" => {
                let prior = self.history.pop().expect("undo offered");
                self.branch = self.sequence;
                self.game = prior.fork;
            }
            _ => {
                let s = self.status().0;
                let (action, actor) = if cmd == "step" {
                    (Strategy::Direct.pick(s), "agent")
                } else {
                    self.branch = self.sequence;
                    (
                        s.choices()
                            .into_iter()
                            .find(|&a| describe(a).0 == cmd)
                            .expect("offered choice"),
                        "human",
                    )
                };
                let fork = self.game.clone();
                assert!(self.game.decide(action));
                let step = Step {
                    actor,
                    action,
                    start: s.tick,
                    end: self.status().0.tick,
                };
                self.history.push(Checkpoint {
                    fork,
                    step,
                    parent: previous,
                });
            }
        }
        self.frame(
            json!({"from":previous,"to":self.branch,"point":intent.point,"source":intent.plugin,
            "actor":intent.actor,"surface":intent.surface,"requested":cmd,
            "prefix":self.history.last().map(|c|c.parent)}),
        )
    }
}
