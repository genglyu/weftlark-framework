//! Reserve a conflict-free pair of throws for all durations in the public intervals.
//! These are logical attention slots, not predictions of contact dynamics.
use super::stop;
use serde::Deserialize;
use serde_json::{Value, json};
use weftlark_grove::{Agenda, Limits, Stamp, World, simulate};

#[derive(Deserialize)]
struct Item {
    phase: String,
    min: u32,
    max: u32,
    due: Option<u32>,
}

#[derive(Deserialize)]
pub struct View {
    items: Vec<Item>,
}

// Reserve one decision per possible catch tick. The two duration ranges
// are independent, so an overlap is a concrete concurrent-demand witness.
struct Calendar {
    slots: Vec<u32>,
    last: Option<u64>,
    left: usize,
}

impl World for Calendar {
    type Event = ();
    type View = ();
    type Action = ();
    type Output = bool;

    fn start(&mut self, a: &mut Agenda<()>) {
        for &t in &self.slots {
            a.at(t.into(), 0, ());
        }
    }
    fn observe(&self, _: Stamp, _: &()) -> Option<()> {
        None
    }
    fn step(&mut self, _: (), _: Option<()>, a: &mut Agenda<()>) -> Option<bool> {
        if self.last.replace(a.tick()) == Some(a.tick()) {
            return Some(false);
        }
        self.left -= 1;
        (self.left == 0).then_some(true)
    }
}

fn fits(first: &Item, second: &Item, gap: u32, remaining: u32) -> bool {
    let mut slots = vec![0, gap];
    if first.min != first.max || second.min != second.max {
        // A single look covers both objects only after the second launch.
        slots.push(gap + 1);
    }
    slots.extend(first.min..=first.max);
    slots.extend(gap + second.min..=gap + second.max);
    let left = slots.len();
    let limits = Limits {
        through: u64::from(remaining - 1),
        events: left,
        pending: left,
    };
    simulate(
        Calendar {
            slots,
            last: None,
            left,
        },
        limits,
        |_| (),
    )
    .outcome
        == Ok(true)
}

#[derive(Default)]
pub struct Memory {
    next: Option<(usize, u32)>,
    earliest: Vec<u32>,
}

impl Memory {
    fn launch(&mut self, items: &[Item], i: usize, tick: u32) -> Value {
        self.earliest[i] = tick + items[i].min;
        json!({"op":"start","item":i})
    }

    pub fn choose(&mut self, v: View, tick: u32, remaining: u32) -> Value {
        let items = &v.items;
        if !(1..=2).contains(&items.len())
            || items
                .iter()
                .any(|x| !(2..=32).contains(&x.min) || !(x.min..=32).contains(&x.max))
        {
            return stop();
        }
        self.earliest.resize(items.len(), 0);
        if let Some(i) = items.iter().position(|x| x.due == Some(tick)) {
            return json!({"op":"take","item":i});
        }
        if let Some((i, at)) = self.next {
            if tick < at {
                return json!({"op":"wait"});
            }
            self.next = None;
            if items.get(i).is_none_or(|x| x.phase != "held") {
                return stop();
            }
            return self.launch(items, i, tick);
        }
        if items.iter().all(|x| x.phase == "held") {
            if items.len() == 1 {
                return self.launch(items, 0, tick);
            }
            // Both hands must be free before the first possible catch.
            for gap in 1..items[0].min.max(items[1].min) {
                for i in 0..2 {
                    if gap < items[i].min && fits(&items[i], &items[1 - i], gap, remaining) {
                        self.next = Some((1 - i, tick + gap));
                        return self.launch(items, i, tick);
                    }
                }
            }
            // No robust open schedule found. Make a best-effort attempt in
            // this simulation only. Its score remains visible even on failure.
            self.next = Some((1, tick + 1));
            return self.launch(items, 0, tick);
        }
        if let Some(i) = items
            .iter()
            .position(|x| x.phase == "moving" && x.due.is_none())
        {
            if tick >= self.earliest[i] {
                return json!({"op":"take","item":i});
            }
            return json!({"op":"look"});
        }
        if let Some(i) = items.iter().position(|x| x.phase == "done") {
            return json!({"op":"park","item":i});
        }
        json!({"op":"wait"})
    }
}
