//! Explore the graph actually exposed so far, without a map or fault schedule.
use super::stop;
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::{BTreeSet, VecDeque};

#[derive(Deserialize)]
struct Bot {
    id: String,
    node: String,
    kg: u32,
    online: bool,
    load: Option<String>,
}

#[derive(Deserialize)]
struct Job {
    id: String,
    from: String,
    to: String,
    kg: u32,
    state: String,
}

#[derive(Deserialize)]
pub struct View {
    bots: Vec<Bot>,
    jobs: Vec<Job>,
    scanned: Vec<String>,
    edges: Vec<[String; 2]>,
}

impl View {
    // The first unscanned node in breadth-first order is the fallback when
    // no path to the goal is known. Rebuild after every motion, including refusals.
    fn route(&self, bot: &Bot, target: &str) -> Value {
        let mut queue = VecDeque::from([(&bot.node, None)]);
        let mut seen = BTreeSet::from([&bot.node]);
        let mut frontier = None;
        let go = |dest: &String| json!({"op":"move","bot":bot.id,"to":dest});
        while let Some((node, first)) = queue.pop_front() {
            if node == target
                && let Some(step) = first
            {
                return go(step);
            }
            if !self.scanned.contains(node) && frontier.is_none() {
                frontier = Some(first);
            }
            for [a, b] in &self.edges {
                let other = if a == node {
                    b
                } else if b == node {
                    a
                } else {
                    continue;
                };
                if seen.insert(other) {
                    queue.push_back((other, Some(first.unwrap_or(other))));
                }
            }
        }
        match frontier {
            Some(Some(step)) => go(step),
            Some(None) => json!({"op":"scan","bot":bot.id}),
            None => stop(),
        }
    }
}

pub fn choose(v: View) -> Value {
    let online = || v.bots.iter().filter(|b| b.online);
    if let Some(b) = online().find(|b| b.load.is_some()) {
        let Some(j) = v.jobs.iter().find(|j| Some(&j.id) == b.load.as_ref()) else {
            return stop();
        };
        return if b.node == j.to {
            json!({"op":"unload","bot":b.id})
        } else {
            v.route(b, &j.to)
        };
    }
    if v.scanned.is_empty()
        && let Some(b) = online().find(|b| b.kg == 0)
    {
        return json!({"op":"scan","bot":b.id});
    }
    for j in v.jobs.iter().filter(|j| j.state == "ready") {
        if let Some(b) = online().filter(|b| b.kg >= j.kg).min_by_key(|b| b.kg) {
            return if b.node == j.from {
                json!({"op":"load","bot":b.id,"job":j.id})
            } else {
                v.route(b, &j.from)
            };
        }
    }
    online()
        .find(|b| b.node != "yard")
        .map_or_else(stop, |b| v.route(b, "yard"))
}
