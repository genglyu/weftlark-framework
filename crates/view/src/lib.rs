//! Optional, non-real-time presentation. A2UI v0.9.1, wire version v0.9.
//! Give plugins a public read model, never a driver, authority or hidden world.
//! Host instances and authorized actors come from the application, not the UI.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Id;
use weftlark_wire::parse::parse;

pub const BASIC: &str = "https://a2ui.org/specification/v0_9/catalogs/basic/catalog.json";

/// Dependencies must already be mounted. Dependents are dropped first.
/// A plugin owns its resources via Drop. All callbacks are trusted host code.
pub trait Plugin<S> {
    fn id(&self) -> &'static str;
    fn requires(&self) -> &'static [&'static str] {
        &[]
    }
    fn render(&self, public: &S) -> Panel;
}

#[derive(Default)]
pub struct Panel {
    pub title: String,
    pub lines: Vec<String>,
    /// Stable semantic names paired with display labels. No script or URL.
    pub buttons: Vec<(&'static str, String)>,
}

/// Only the trusted host can provide this current menu. Time is in one
/// receiver clock, start inclusive and end exclusive. Rotate point on change.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Offer {
    pub actor: String,
    pub branch: String,
    pub point: String,
    pub since: u64,
    pub until: u64,
    pub choices: Vec<String>,
}

impl Offer {
    fn valid(&self) -> bool {
        self.since < self.until
            && [&self.actor, &self.branch, &self.point]
                .into_iter()
                .all(|s| Id::is_token(s))
            && !self.choices.is_empty()
            && self.choices.iter().all(|s| Id::is_token(s))
            && self.choices.iter().collect::<BTreeSet<_>>().len() == self.choices.len()
    }
}

/// Receipt for an intent only. The domain still checks its own rules.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Intent {
    pub actor: String,
    pub branch: String,
    pub point: String,
    pub surface: String,
    pub plugin: &'static str,
    pub choice: String,
    pub received: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Plugin,
    Dependency,
    Offer,
    Exhausted,
    Inactive,
    Stale,
    Actor,
    Window,
    Message,
    Choice,
}

struct Live {
    offer: Offer,
    // Source component -> exact action and plugin.
    buttons: BTreeMap<String, (&'static str, &'static str)>,
}

struct Mounted<S> {
    id: &'static str,
    dependencies: &'static [&'static str],
    plugin: Box<dyn Plugin<S>>,
}

/// One serial presentation stream. Use a fresh ID per stream, including after
/// restart. Publish replaces the entire surface, sealing all previous buttons.
pub struct Board<S> {
    stream: String,
    sequence: u64,
    plugins: Vec<Mounted<S>>,
    surface: Option<String>,
    active: Option<Live>,
}

impl<S> Board<S> {
    pub fn new(stream: &str) -> Option<Self> {
        Id::is_token(stream).then(|| Self {
            stream: stream.into(),
            sequence: 0,
            plugins: vec![],
            surface: None,
            active: None,
        })
    }

    pub fn mount(&mut self, plugin: impl Plugin<S> + 'static) -> Result<(), Error> {
        let id = plugin.id();
        let dependencies = plugin.requires();
        if !Id::is_token(id) || self.plugins.iter().any(|p| p.id == id) {
            return Err(Error::Plugin);
        }
        if dependencies
            .iter()
            .any(|d| !self.plugins.iter().any(|p| p.id == *d))
        {
            return Err(Error::Dependency);
        }
        self.revoke();
        self.plugins.push(Mounted {
            id,
            dependencies,
            plugin: Box::new(plugin),
        });
        Ok(())
    }

    /// Revoke before dropping dependencies. Publish again or send close()
    /// to retire the old client-side surface, even on partial detach.
    pub fn unmount(&mut self, id: &str) -> Vec<&'static str> {
        let mut gone = BTreeSet::new();
        for p in &self.plugins {
            if p.id == id || p.dependencies.iter().any(|d| gone.contains(d)) {
                gone.insert(p.id);
            }
        }
        if gone.is_empty() {
            return Vec::new();
        }
        self.revoke();
        let mut order = Vec::new();
        for i in (0..self.plugins.len()).rev() {
            if gone.contains(self.plugins[i].id) {
                order.push(self.plugins.remove(i).id);
            }
        }
        order
    }

    pub fn revoke(&mut self) {
        self.active = None;
    }

    pub fn close(&mut self) -> Vec<Value> {
        self.revoke();
        self.surface
            .take()
            .map(|id| {
                json!({
                    "version":"v0.9","deleteSurface":{"surfaceId":id}
                })
            })
            .into_iter()
            .collect()
    }

    /// Emits complete Basic Catalog frames. None means inspect only.
    /// Unsupported plugin commands are omitted. A failed publish revokes
    /// outstanding intents even if the transport still shows an old frame.
    pub fn publish(&mut self, public: &S, offer: Option<Offer>) -> Result<Vec<Value>, Error> {
        self.revoke();
        if self.plugins.is_empty() {
            return Ok(self.close());
        }
        if offer.as_ref().is_some_and(|o| !o.valid()) {
            return Err(Error::Offer);
        }
        self.sequence = self.sequence.checked_add(1).ok_or(Error::Exhausted)?;
        let id = format!("{}.{}", self.stream, self.sequence);
        let mut buttons = BTreeMap::new();
        let mut components = Vec::new();
        let mut root = Vec::new();
        let mut values = BTreeMap::new();
        for p in &self.plugins {
            let panel = p.plugin.render(public);
            let section = format!("panel.{}", p.id);
            let mut children = Vec::new();
            for (i, text) in std::iter::once(panel.title).chain(panel.lines).enumerate() {
                let field = format!("line{}", values.len());
                let key = format!("text.{}.{}", p.id, i);
                components.push(json!({"id":key,"component":"Text",
                    "text":{"path":format!("/{field}")},"variant":if i==0 {"h3"} else {"body"}}));
                values.insert(field, text);
                children.push(key);
            }
            if let Some(scope) = &offer {
                for (action, label) in panel.buttons {
                    if !scope.choices.iter().any(|s| s == action) {
                        continue;
                    }
                    let key = format!("option.{}", buttons.len());
                    let child = format!("label.{}", buttons.len());
                    buttons.insert(key.clone(), (action, p.id));
                    components.push(json!({"id":child,"component":"Text","text":label}));
                    components.push(json!({"id":key,"component":"Button","child":child,
                        "action":{"event":{"name":action,"context":context(scope)}}}));
                    children.push(key);
                }
            }
            components.push(json!({"id":section,"component":"Column","children":children}));
            root.push(section);
        }
        components.push(json!({"id":"root","component":"Column","children":root}));
        let mut messages = self.close();
        messages.push(json!({"version":"v0.9","createSurface":{"surfaceId":id,"catalogId":BASIC}}));
        messages.push(
            json!({"version":"v0.9","updateDataModel":{"surfaceId":id,"path":"/","value":values}}),
        );
        messages.push(
            json!({"version":"v0.9","updateComponents":{"surfaceId":id,"components":components}}),
        );
        self.surface = Some(id);
        self.active = offer.map(|offer| Live { offer, buttons });
        Ok(messages)
    }

    /// Recheck host state, actor and local time on reception. A valid action
    /// consumes all siblings, including buttons in other plugins. A revoked
    /// window cannot be reopened by repeating the same current argument.
    /// The host must retire the decision itself before publishing another menu.
    pub fn submit(
        &mut self,
        raw: &[u8],
        actor: &str,
        now: u64,
        current: Option<&Offer>,
    ) -> Result<Intent, Error> {
        let live = self.active.as_ref().ok_or(Error::Inactive)?;
        if current != Some(&live.offer) {
            self.revoke();
            return Err(Error::Stale);
        }
        if !(live.offer.since..live.offer.until).contains(&now) {
            self.revoke();
            return Err(Error::Window);
        }
        if actor != live.offer.actor {
            return Err(Error::Actor);
        }
        let packet = parse(&mut raw.to_vec()).ok_or(Error::Message)?;
        let a = &packet["action"];
        if packet.as_object().map(|m| m.len()) != Some(2)
            || packet["version"] != "v0.9"
            || a.as_object().map(|m| m.len()) != Some(5)
            || !a["timestamp"].as_str().is_some_and(utc)
        {
            return Err(Error::Message);
        }
        let surface = self.surface.as_deref().ok_or(Error::Inactive)?;
        if a["surfaceId"] != surface || a["context"] != context(&live.offer) {
            return Err(Error::Stale);
        }
        let source = a["sourceComponentId"].as_str().ok_or(Error::Message)?;
        let &(name, plugin) = live.buttons.get(source).ok_or(Error::Choice)?;
        if a["name"] != name {
            return Err(Error::Choice);
        }
        let receipt = Intent {
            actor: actor.into(),
            branch: live.offer.branch.clone(),
            point: live.offer.point.clone(),
            surface: surface.into(),
            plugin,
            choice: name.into(),
            received: now,
        };
        self.revoke();
        Ok(receipt)
    }
}

impl<S> Drop for Board<S> {
    fn drop(&mut self) {
        self.revoke();
        while self.plugins.pop().is_some() {}
    }
}

fn context(scope: &Offer) -> Value {
    json!({"branch":scope.branch,"point":scope.point})
}

// Accepted client timestamp subset: UTC, seconds or milliseconds. Kept
// separate from the host clock used to check validity.
fn utc(s: &str) -> bool {
    let bytes = s.as_bytes();
    if !s.is_ascii() || !matches!(s.len(), 20 | 24) || !s.ends_with('Z') {
        return false;
    }
    for (i, b) in bytes[..s.len() - 1].iter().enumerate() {
        if !match i {
            4 | 7 => *b == b'-',
            10 => *b == b'T',
            13 | 16 => *b == b':',
            19 => *b == b'.',
            _ => b.is_ascii_digit(),
        } {
            return false;
        }
    }
    let part = |a, b| s[a..b].parse::<u32>().unwrap_or(u32::MAX);
    let year = part(0, 4);
    let last = match part(5, 7) {
        2 if year.is_multiple_of(400) || (year.is_multiple_of(4) && !year.is_multiple_of(100)) => {
            29
        }
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        _ => 0,
    };
    (1..=last).contains(&part(8, 10)) && part(11, 13) < 24 && part(14, 16) < 60 && part(17, 19) < 60
}
