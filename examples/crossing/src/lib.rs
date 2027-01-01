//! 雾谷接力. A small courier task with no rendering dependency by default.
use weftlark_grove::{Agenda, Branch, Limits, Stamp, World, simulate};

#[cfg(feature = "view")]
pub mod ui;
#[cfg(all(feature = "view", target_arch = "wasm32"))]
mod web;

pub const LIMITS: Limits = Limits {
    through: 12,
    events: 24,
    pending: 1,
};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Lesson {
    Clear,
    Mist,
    Gale,
}
impl Lesson {
    pub fn deadline(self) -> u64 {
        if self == Self::Clear { 2 } else { 3 }
    }
    pub fn scout_cost(self) -> u64 {
        if self == Self::Gale { 2 } else { 1 }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Lane {
    North,
    South,
}
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Place {
    Dock,
    Bank(Lane),
    Nest,
}
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Action {
    Scout,
    Pack,
    Go(Lane),
    Repair,
    Return,
    Deliver,
}

/// This same small state is available both to the agent and to the operator.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Sight {
    pub lesson: Lesson,
    pub place: Place,
    pub open: Option<Lane>,
    pub tick: u64,
    pub scouted: bool,
    pub equipped: bool,
    pub fixed: bool,
    pub returned: bool,
}
impl Sight {
    pub fn choices(&self) -> Vec<Action> {
        use Action::*;
        match self.place {
            Place::Dock => {
                let mut choices = Vec::new();
                if self.open.is_none() {
                    choices.push(Scout);
                }
                if self.lesson == Lesson::Gale && !self.equipped {
                    choices.push(Pack);
                }
                choices.extend([Go(Lane::North), Go(Lane::South)]);
                choices
            }
            Place::Bank(lane) if Some(lane) == self.open || self.equipped || self.fixed => {
                vec![Deliver]
            }
            Place::Bank(_) if self.returned => vec![Repair],
            Place::Bank(_) => vec![Repair, Return],
            Place::Nest => vec![],
        }
    }

    pub fn cost(&self, a: Action) -> u64 {
        match a {
            Action::Scout => self.lesson.scout_cost(),
            Action::Repair => 2,
            _ => 1,
        }
    }
}

#[derive(Clone)]
pub struct Valley {
    passable: Lane,
    state: Sight,
}

#[derive(Clone)]
pub enum Event {
    Choose,
    Effect(Action),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Verdict {
    Delivered { state: Sight, on_time: bool },
    Invalid,
}

impl Valley {
    pub fn new(lesson: Lesson, passable: Lane) -> Self {
        let state = Sight {
            lesson,
            place: Place::Dock,
            open: (lesson == Lesson::Clear).then_some(passable),
            tick: 0,
            scouted: false,
            equipped: false,
            fixed: false,
            returned: false,
        };
        Self { passable, state }
    }

    pub fn begin(self) -> Branch<Self> {
        Branch::new(self, LIMITS)
    }
}

impl World for Valley {
    type View = Sight;
    type Action = Action;
    type Event = Event;
    type Output = Verdict;

    fn start(&mut self, q: &mut Agenda<Event>) {
        q.at(0, 1, Event::Choose);
    }

    fn observe(&self, _: Stamp, e: &Event) -> Option<Sight> {
        matches!(e, Event::Choose).then_some(self.state)
    }

    fn step(&mut self, e: Event, a: Option<Action>, q: &mut Agenda<Event>) -> Option<Verdict> {
        match e {
            Event::Choose => {
                let action = a?;
                if !self.state.choices().contains(&action) {
                    return Some(Verdict::Invalid);
                }
                q.after(self.state.cost(action), 0, Event::Effect(action));
            }
            Event::Effect(action) => {
                let s = &mut self.state;
                s.tick = q.tick();
                match action {
                    Action::Scout => {
                        s.scouted = true;
                        s.open = Some(self.passable);
                    }
                    Action::Pack => s.equipped = true,
                    Action::Go(lane) => {
                        s.place = Place::Bank(lane);
                        s.open = Some(self.passable);
                    }
                    Action::Repair => s.fixed = true,
                    Action::Return => {
                        s.returned = true;
                        s.place = Place::Dock;
                    }
                    Action::Deliver => {
                        s.place = Place::Nest;
                        return Some(Verdict::Delivered {
                            state: *s,
                            on_time: s.tick <= s.lesson.deadline(),
                        });
                    }
                }
                q.after(0, 1, Event::Choose);
            }
        }
        None
    }
}

#[derive(Clone, Copy, Debug)]
pub enum Strategy {
    Direct,
    Survey,
    Adaptive,
}

impl Strategy {
    pub fn pick(self, s: Sight) -> Action {
        match s.place {
            Place::Dock => {
                if let Some(lane) = s.open {
                    return Action::Go(lane);
                }
                if s.equipped {
                    return Action::Go(Lane::North);
                }
                match self {
                    Self::Direct => Action::Go(Lane::North),
                    Self::Adaptive if s.lesson == Lesson::Gale => Action::Pack,
                    _ => Action::Scout,
                }
            }
            Place::Bank(_) => s.choices()[0],
            Place::Nest => unreachable!("delivery is a terminal event"),
        }
    }
}

/// The same enumerated starting conditions for all three fixed policies.
pub fn batch() -> Vec<(Lesson, Lane, Strategy, Verdict)> {
    let mut rows = vec![];
    for lesson in [Lesson::Clear, Lesson::Mist, Lesson::Gale] {
        for lane in [Lane::North, Lane::South] {
            for policy in [Strategy::Direct, Strategy::Survey, Strategy::Adaptive] {
                let result = simulate(Valley::new(lesson, lane), LIMITS, |s| policy.pick(s));
                rows.push((
                    lesson,
                    lane,
                    policy,
                    result.outcome.expect("bounded scenario"),
                ));
            }
        }
    }
    rows
}
