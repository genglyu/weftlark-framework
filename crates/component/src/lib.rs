//! Component 1. A serial, non-real-time host for trusted adapters.
//!
//! Install passive services. The caller runs start, work and cleanup outside
//! the state transitions and reports their actual outcomes. Nothing here
//! grants device access, cancels external work or proves physical release.
//! Keep one owner. Dropping the host also loses its in-memory obligations.
#![forbid(unsafe_code)]

pub mod composition;
pub mod parallel;

use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;
use weftlark::Id;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Invalid,
    Occupied,
    Cycle,
    Stale,
    Phase,
    Dependency,
    Busy,
    Exhausted,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Phase {
    Waiting,
    Starting,
    Ready,
    Draining,
    Cleaning,
    Failed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    Done,
    Failed,
    /// No terminal evidence. The current attempt remains outstanding.
    Unknown,
}

/// A local reference. Even identical names and numbers in two hosts differ.
/// Never serialize the counter alone as an external identity.
#[derive(Debug, Clone)]
pub struct Instance {
    domain: Arc<()>,
    name: Arc<str>,
    generation: u64,
}

impl Instance {
    pub fn name(&self) -> &str {
        &self.name
    }
    pub fn generation(&self) -> u64 {
        self.generation
    }
}

impl PartialEq for Instance {
    fn eq(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.domain, &other.domain) && self.generation == other.generation
    }
}
impl Eq for Instance {}

/// One admitted operation. Cloning or dropping this receipt never ends it.
#[derive(Debug, Clone, PartialEq, Eq)]
#[must_use]
pub struct Call {
    owner: Instance,
    number: u64,
}

impl Call {
    pub fn identity(&self) -> (&Instance, u64) {
        (&self.owner, self.number)
    }
}

/// A retry receives a different ticket. Only the owner reports its outcome.
#[derive(Debug, Clone, PartialEq, Eq)]
#[must_use]
pub struct Cleanup {
    owner: Instance,
    number: u64,
}

impl Cleanup {
    pub fn identity(&self) -> (&Instance, u64) {
        (&self.owner, self.number)
    }
}

/// Inspect retained work without reissuing a lost ticket or opening a service.
#[derive(Debug)]
pub struct Outstanding<'a> {
    pub starting: bool,
    pub calls: &'a BTreeSet<u64>,
    pub consumers: Vec<&'a Instance>,
    pub cleanup: Option<u64>,
}

struct Entry<S> {
    id: Instance,
    service: S,
    phase: Phase,
    requires: Vec<String>,
    pins: Vec<Instance>,
    // A name cannot change hands while pinned. Keep each reverse edge
    // through revoke, unknown results and failed cleanups.
    consumers: BTreeSet<Arc<str>>,
    starting: bool,
    calls: BTreeSet<u64>,
    cleanup: Option<u64>,
}

/// One registry per management domain. S can be an enum or trait object.
/// Give extensions checked tickets, never a raw driver or the host itself.
pub struct Host<S> {
    domain: Arc<()>,
    last: u64,
    entries: BTreeMap<String, Entry<S>>,
}

impl<S> Default for Host<S> {
    fn default() -> Self {
        Self::new()
    }
}

impl<S> Host<S> {
    pub fn new() -> Self {
        Self {
            domain: Arc::new(()),
            last: 0,
            entries: BTreeMap::new(),
        }
    }

    fn next(&mut self) -> Result<u64, Error> {
        self.last = self.last.checked_add(1).ok_or(Error::Exhausted)?;
        Ok(self.last)
    }

    fn entry(&self, id: &Instance) -> Result<&Entry<S>, Error> {
        self.entries
            .get(id.name())
            .filter(|e| e.id == *id)
            .ok_or(Error::Stale)
    }

    fn entry_mut(&mut self, id: &Instance) -> Result<&mut Entry<S>, Error> {
        self.entries
            .get_mut(id.name())
            .filter(|e| e.id == *id)
            .ok_or(Error::Stale)
    }

    /// Include waiting and retained entries for the supervisor, even after
    /// ordinary lookup stops finding them.
    pub fn instances(&self) -> impl Iterator<Item = &Instance> {
        self.entries.values().map(|e| &e.id)
    }

    pub fn lookup(&self, name: &str) -> Option<Instance> {
        self.entries
            .get(name)
            .filter(|e| e.phase == Phase::Ready)
            .map(|e| e.id.clone())
    }

    /// Resolve names without reserving services or starting work. Inspect
    /// this selection before passing the exact instances back to start.
    pub fn select(&self, id: &Instance) -> Result<Vec<Instance>, Error> {
        let e = self.entry(id)?;
        if e.phase != Phase::Waiting {
            return Err(Error::Phase);
        }
        e.requires
            .iter()
            .map(|name| self.lookup(name).ok_or(Error::Dependency))
            .collect()
    }

    pub fn phase(&self, id: &Instance) -> Result<Phase, Error> {
        Ok(self.entry(id)?.phase)
    }

    /// Direct consumers retain this generation until their own cleanup succeeds.
    pub fn outstanding(&self, id: &Instance) -> Result<Outstanding<'_>, Error> {
        let entry = self.entry(id)?;
        Ok(Outstanding {
            starting: entry.starting,
            calls: &entry.calls,
            consumers: entry
                .consumers
                .iter()
                .map(|n| &self.entries[n.as_ref()].id)
                .collect(),
            cleanup: entry.cleanup,
        })
    }

    /// Direct dependencies in declaration order. Empty before start.
    pub fn dependencies(&self, id: &Instance) -> Result<&[Instance], Error> {
        Ok(&self.entry(id)?.pins)
    }

    /// Register an inert service. The caller retains responsibility for any
    /// external resources if registration is rejected.
    pub fn install(
        &mut self,
        name: &str,
        requires: &[&str],
        service: S,
    ) -> Result<Instance, Error> {
        if !Id::is_token(name)
            || !requires.iter().all(|s| Id::is_token(s))
            || requires.iter().collect::<BTreeSet<_>>().len() != requires.len()
        {
            return Err(Error::Invalid);
        }
        if self.entries.contains_key(name) {
            return Err(Error::Occupied);
        }
        // Only the new name can close a cycle. Walk unresolved declarations
        // too, without recursive calls on arbitrary-depth graphs.
        let mut seen = BTreeSet::new();
        let mut todo = requires.to_vec();
        while let Some(key) = todo.pop() {
            if key == name {
                return Err(Error::Cycle);
            }
            if seen.insert(key)
                && let Some(e) = self.entries.get(key)
            {
                todo.extend(e.requires.iter().map(String::as_str));
            }
        }
        let id = Instance {
            generation: self.next()?,
            domain: self.domain.clone(),
            name: name.into(),
        };
        self.entries.insert(
            name.into(),
            Entry {
                id: id.clone(),
                service,
                phase: Phase::Waiting,
                requires: requires.iter().map(|s| s.to_string()).collect(),
                pins: vec![],
                consumers: BTreeSet::new(),
                starting: false,
                calls: BTreeSet::new(),
                cleanup: None,
            },
        );
        Ok(id)
    }

    /// Check the entire selection before changing any binding. No implicit
    /// substitution if an upstream was replaced since selection.
    pub fn start(&mut self, id: &Instance, pins: &[Instance]) -> Result<(), Error> {
        let e = self.entry(id)?;
        if e.phase != Phase::Waiting {
            return Err(Error::Phase);
        }
        if pins.len() != e.requires.len()
            || !e
                .requires
                .iter()
                .zip(pins)
                .all(|(key, p)| key == p.name() && self.phase(p) == Ok(Phase::Ready))
        {
            return Err(Error::Dependency);
        }
        for pin in pins {
            self.entries
                .get_mut(pin.name())
                .unwrap()
                .consumers
                .insert(id.name.clone());
        }
        let e = self.entry_mut(id)?;
        e.phase = Phase::Starting;
        e.starting = true;
        e.pins = pins.to_vec();
        Ok(())
    }

    /// Access for setup only. The pending start itself pins the instance.
    pub fn starting(&self, id: &Instance) -> Result<&S, Error> {
        let e = self.entry(id)?;
        if e.phase != Phase::Starting {
            return Err(Error::Phase);
        }
        Ok(&e.service)
    }

    /// Report the one start's terminal outcome. A late success after
    /// withdrawal clears the pending work but can never reopen the path.
    pub fn started(&mut self, id: &Instance, ok: bool) -> Result<Phase, Error> {
        let e = self.entry_mut(id)?;
        if !e.starting {
            return Err(Error::Phase);
        }
        e.starting = false;
        if e.phase == Phase::Starting {
            e.phase = if ok { Phase::Ready } else { Phase::Draining };
        }
        Ok(e.phase)
    }

    pub fn begin(&mut self, id: &Instance) -> Result<Call, Error> {
        if self.phase(id)? != Phase::Ready {
            return Err(Error::Phase);
        }
        let number = self.next()?;
        self.entry_mut(id)?.calls.insert(number);
        Ok(Call {
            owner: id.clone(),
            number,
        })
    }

    /// Checked access for a single borrow. Protect the actual point of use
    /// separately. A cloned service value cannot be revoked by this library.
    pub fn access(&self, call: &Call) -> Result<&S, Error> {
        let e = self.entry(&call.owner)?;
        if !e.calls.contains(&call.number) {
            return Err(Error::Stale);
        }
        if e.phase != Phase::Ready {
            return Err(Error::Phase);
        }
        Ok(&e.service)
    }

    /// Report quiescence of exactly this call, even after revocation.
    pub fn finish(&mut self, call: &Call) -> Result<(), Error> {
        if !self.entry_mut(&call.owner)?.calls.remove(&call.number) {
            return Err(Error::Stale);
        }
        Ok(())
    }

    /// Seal the complete bound subgraph before any callback. Returns newly
    /// sealed instances, not permission to destroy them in this order.
    pub fn retire(&mut self, id: &Instance) -> Result<Vec<Instance>, Error> {
        self.entry(id)?;
        let mut todo = vec![id.name.clone()];
        let mut closed = Vec::new();
        while let Some(key) = todo.pop() {
            let e = self.entries.get_mut(key.as_ref()).unwrap();
            if matches!(e.phase, Phase::Waiting | Phase::Starting | Phase::Ready) {
                e.phase = Phase::Draining;
                closed.push(e.id.clone());
                todo.extend(e.consumers.iter().cloned());
            }
        }
        Ok(closed)
    }

    /// Admit one attempt. On Failed the caller must determine that retrying
    /// the unfinished steps is appropriate. A timeout alone cannot do so.
    pub fn begin_cleanup(&mut self, id: &Instance) -> Result<Cleanup, Error> {
        let e = self.entry(id)?;
        if !matches!(e.phase, Phase::Draining | Phase::Failed) {
            return Err(Error::Phase);
        }
        if e.starting || !e.calls.is_empty() || !e.consumers.is_empty() {
            return Err(Error::Busy);
        }
        let number = self.next()?;
        let e = self.entry_mut(id)?;
        e.phase = Phase::Cleaning;
        e.cleanup = Some(number);
        Ok(Cleanup {
            owner: id.clone(),
            number,
        })
    }

    pub fn cleaning(&self, attempt: &Cleanup) -> Result<&S, Error> {
        let e = self.entry(&attempt.owner)?;
        if e.cleanup != Some(attempt.number) {
            return Err(Error::Stale);
        }
        Ok(&e.service)
    }

    /// Done releases the software slot only. External obligations and the
    /// returned value are still the responsibility of the trusted adapter.
    pub fn cleaned(&mut self, attempt: &Cleanup, outcome: Outcome) -> Result<Option<S>, Error> {
        self.cleaning(attempt)?;
        match outcome {
            Outcome::Unknown => Ok(None),
            Outcome::Failed => {
                let e = self.entry_mut(&attempt.owner)?;
                e.cleanup = None;
                e.phase = Phase::Failed;
                Ok(None)
            }
            Outcome::Done => {
                let e = self.entries.remove(attempt.owner.name()).unwrap();
                for pin in e.pins {
                    self.entries
                        .get_mut(pin.name())
                        .unwrap()
                        .consumers
                        .remove(e.id.name());
                }
                Ok(Some(e.service))
            }
        }
    }
}
