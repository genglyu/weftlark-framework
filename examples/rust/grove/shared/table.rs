//! Reacquire after loss. Never infer the final result from an open gripper.
use super::stop;
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Deserialize)]
struct Item {
    item: String,
    station: String,
    arm: String,
    state: String,
}

#[derive(Deserialize)]
pub struct View {
    base: String,
    braced: bool,
    clear: bool,
    items: Vec<Item>,
}

#[derive(Default)]
pub struct Memory {
    tried_left: bool,
}

impl Memory {
    pub fn choose(&mut self, v: View) -> Value {
        if v.clear {
            return stop();
        }
        if !v.braced {
            return json!({"op":"brace"});
        }
        let here = || v.items.iter().filter(|x| x.station == v.base);
        if let Some(x) = here().find(|x| x.state == "held") {
            self.tried_left = false;
            return json!({"op":"place","item":x.item,"arm":x.arm});
        }
        if let Some(x) = here().find(|x| x.state == "ready") {
            return json!({"op":"pick","item":x.item,"arm":x.arm});
        }
        if here().any(|x| x.state == "hidden") {
            let side = if self.tried_left { "right" } else { "left" };
            self.tried_left = !self.tried_left;
            return json!({"op":"look","side":side});
        }
        self.tried_left = false;
        if let Some(x) = v.items.iter().find(|x| x.state != "placed") {
            return json!({"op":"move","station":x.station});
        }
        json!({"op":"clear"})
    }
}
