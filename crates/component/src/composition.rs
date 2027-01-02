//! Composition 1. One node is the private side of a callable capability.
//!
//! Only the short registration, opening and stop transitions share a lock
//! inside a local tree. Never do I/O, control or scheduling under this lock.
//! Distributed adapters must supply their own admission, identity, clocks,
//! continuous revocation and durable evidence. No method here grants a write.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex};
use weftlark::{Digest, Grade, MAX_TIME};

/// Validated externally. The call binds the parent, role, installation, world,
/// run, constraints and goal. Subject is stable across aliases of a provider.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Contract {
    pub call: Digest,
    pub subject: Digest,
    pub until_ns: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct State {
    pub result: Grade,
    pub released: bool,
}

impl Default for State {
    fn default() -> Self {
        Self {
            result: Grade::Unknown,
            released: false,
        }
    }
}

/// Export this projection with an auditable evidence index. Only accept
/// authenticated, independently checked reports for this exact invocation.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Report {
    pub call: Digest,
    pub evidence: Digest,
    pub state: State,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Duplicate,
    Cycle,
    Deadline,
    Clock,
    Stopped,
    NotStopped,
    WrongCall,
    NotIssued,
    Consumed,
    Unavailable,
}

#[derive(Default)]
struct Tree {
    registered: BTreeSet<Digest>,
    stopped: BTreeSet<Digest>,
}

/// A single-use request to instantiate a child. Keep it separate from the
/// resource grant, and use fresh call identities even after host restart.
pub struct Entry {
    contract: Contract,
    start: u64,
    ancestors: Vec<Contract>,
    tree: Arc<Mutex<Tree>>,
}

impl Entry {
    /// The caller is responsible for uniqueness across independent roots.
    pub fn root(contract: Contract) -> Result<Self, Error> {
        if !(1..=MAX_TIME).contains(&contract.until_ns) {
            return Err(Error::Deadline);
        }
        let mut tree = Tree::default();
        tree.registered.insert(contract.call);
        Ok(Self {
            contract,
            start: 0,
            ancestors: Vec::new(),
            tree: Arc::new(Mutex::new(tree)),
        })
    }

    pub fn contract(&self) -> Contract {
        self.contract
    }

    fn cut(&self, tree: &Tree) -> bool {
        tree.stopped.contains(&self.contract.call)
            || self
                .ancestors
                .iter()
                .any(|a| tree.stopped.contains(&a.call))
    }
}

#[derive(Default)]
struct Facts {
    state: State,
    result_proof: Option<Digest>,
    release_proof: Option<Digest>,
}

impl Facts {
    // Monotone merge for the SAME slot. Do not conjoin successive messages.
    fn add(&mut self, r: Report) {
        if r.state.result != Grade::Unknown
            && self.state.result != Grade::Fail
            && self.state.result != r.state.result
        {
            self.state.result = r.state.result;
            self.result_proof = Some(r.evidence);
        }
        if r.state.released && !self.state.released {
            self.state.released = true;
            self.release_proof = Some(r.evidence);
        }
    }
}

enum Phase {
    Reserved,
    Issued,
    Unused,
}
struct Slot {
    contract: Contract,
    phase: Phase,
    facts: Facts,
}

/// All listed children and a separate local finding are required. A node
/// cannot discover a smaller set of obligations after losing a peer.
pub struct Node {
    entry: Entry,
    last: u64,
    local: Facts,
    stopped_here: bool,
    children: BTreeMap<Digest, Slot>,
}

impl Node {
    pub fn new(entry: Entry, required: impl IntoIterator<Item = Contract>) -> Result<Self, Error> {
        let mut children = BTreeMap::new();
        for child in required {
            if child.until_ns <= entry.start || child.until_ns > entry.contract.until_ns {
                return Err(Error::Deadline);
            }
            if child.subject == entry.contract.subject
                || entry.ancestors.iter().any(|p| p.subject == child.subject)
            {
                return Err(Error::Cycle);
            }
            let slot = Slot {
                contract: child,
                phase: Phase::Reserved,
                facts: Facts::default(),
            };
            if children.insert(child.call, slot).is_some() {
                return Err(Error::Duplicate);
            }
        }
        {
            let mut tree = entry.tree.lock().map_err(|_| Error::Unavailable)?;
            if children.keys().any(|key| tree.registered.contains(key)) {
                return Err(Error::Duplicate);
            }
            tree.registered.extend(children.keys().copied());
        }
        Ok(Self {
            last: entry.start,
            entry,
            local: Facts::default(),
            stopped_here: false,
            children,
        })
    }

    pub fn contract(&self) -> Contract {
        self.entry.contract
    }

    /// Observing an ancestor's stop seals admission. It does not witness a
    /// local barrier, prevent an already started operation, or release a slot.
    pub fn stopped(&self) -> bool {
        self.entry
            .tree
            .lock()
            .map_or(true, |tree| self.entry.cut(&tree))
    }

    /// Reserve responsibility before exposing the request. Losing the
    /// returned value or failing to start does not make it an unused slot.
    pub fn issue(&mut self, call: Digest, now_ns: u64) -> Result<Entry, Error> {
        if now_ns < self.last || now_ns > MAX_TIME {
            return Err(Error::Clock);
        }
        self.last = now_ns;
        let slot = self.children.get_mut(&call).ok_or(Error::WrongCall)?;
        if !matches!(slot.phase, Phase::Reserved) {
            return Err(Error::Consumed);
        }
        if now_ns >= slot.contract.until_ns {
            return Err(Error::Deadline);
        }
        let mut ancestors = self.entry.ancestors.clone();
        ancestors.push(self.entry.contract);
        let tree = self.entry.tree.lock().map_err(|_| Error::Unavailable)?;
        if self.entry.cut(&tree) {
            return Err(Error::Stopped);
        }
        slot.phase = Phase::Issued;
        Ok(Entry {
            contract: slot.contract,
            start: now_ns,
            ancestors,
            tree: self.entry.tree.clone(),
        })
    }

    /// Close this node's entry gate permanently, propagating to the local
    /// subtree. The host must separately revoke device grants and supervise.
    pub fn stop(&mut self) {
        if let Ok(mut tree) = self.entry.tree.lock() {
            tree.stopped.insert(self.entry.contract.call);
            self.stopped_here = true;
        }
    }

    /// A verified no-start proof covers the sealed local ingress, queues,
    /// in-flight deliveries and deferred effects. Never inferred from silence.
    pub fn unused(&mut self, call: Digest, proof: Digest) -> Result<(), Error> {
        if !self.stopped_here {
            return Err(Error::NotStopped);
        }
        let slot = self.children.get_mut(&call).ok_or(Error::WrongCall)?;
        if !matches!(slot.phase, Phase::Reserved) {
            return Err(Error::Consumed);
        }
        slot.phase = Phase::Unused;
        slot.facts.add(Report {
            call,
            evidence: proof,
            state: State {
                result: Grade::Unknown,
                released: true,
            },
        });
        Ok(())
    }

    /// Independent common result and local exit, only after the local stop.
    pub fn local(&mut self, report: Report) -> Result<(), Error> {
        if report.call != self.entry.contract.call {
            return Err(Error::WrongCall);
        }
        if !self.stopped_here {
            return Err(Error::NotStopped);
        }
        self.local.add(report);
        Ok(())
    }

    /// Accept only the exact direct child's evidence, even after a stop.
    pub fn receive(&mut self, report: Report) -> Result<(), Error> {
        let slot = self
            .children
            .get_mut(&report.call)
            .ok_or(Error::WrongCall)?;
        if !matches!(slot.phase, Phase::Issued) {
            return Err(Error::NotIssued);
        }
        slot.facts.add(report);
        Ok(())
    }

    /// Conjunction ACROSS required slots, including this node's own evidence.
    pub fn state(&self) -> State {
        self.children
            .values()
            .fold(self.local.state, |a, child| State {
                result: a.result.and(child.facts.state.result),
                released: a.released && child.facts.state.released,
            })
    }

    /// The host retains full receipts. These are the effective result and
    /// release references respectively for one direct slot or the local node.
    pub fn proofs(&self, call: Digest) -> Result<(Option<Digest>, Option<Digest>), Error> {
        let facts = if call == self.entry.contract.call {
            &self.local
        } else {
            &self.children.get(&call).ok_or(Error::WrongCall)?.facts
        };
        Ok((facts.result_proof, facts.release_proof))
    }

    pub fn report(&self, evidence: Digest) -> Report {
        Report {
            call: self.entry.contract.call,
            evidence,
            state: self.state(),
        }
    }
}
