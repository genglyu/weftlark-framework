//! Provisional read-only allocation over scarce, independently owned ports.
//! No timers, device handles, authority, or receipt inference. The caller
//! supplies the common order and already verified eligible owners per slot.

/// Order a ring by parity of the distance from an agreed origin, then
/// distance. All indices are zero-based. A rotation is a configuration
/// choice. This function does not look for, or assume, unoccupied places.
pub const fn ring_rank(size: usize, origin: usize, index: usize) -> Option<(bool, usize)> {
    if index >= size || origin >= size {
        return None;
    }
    let distance = if index >= origin {
        index - origin
    } else {
        size - (origin - index)
    };
    Some((distance % 2 != 0, distance))
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Policy {
    /// Use the same strict request order at every owner.
    Common,
    /// Comparison policy. Prefer a local request even if it cannot win
    /// the other ports it needs.
    LocalFirst,
}

impl Policy {
    /// Local ordering key for one provisional vote. `rank` is the position
    /// in the frozen priority list. Smaller keys win.
    pub const fn key(self, rank: usize, local: bool) -> (bool, usize) {
        (matches!(self, Self::LocalFirst) && !local, rank)
    }
}

#[cfg(feature = "alloc")]
mod slot {
    use super::Policy;
    use alloc::collections::{BTreeMap, BTreeSet};

    /// The question ID and the requesting member are different identities.
    #[derive(Debug, Clone, Eq, PartialEq)]
    pub struct Demand<T> {
        pub question: T,
        pub member: T,
        pub ports: BTreeSet<T>,
    }

    #[derive(Debug, Clone, Eq, PartialEq)]
    pub struct Allocation<T> {
        /// Owner to tentative question. Only one vote per eligible owner.
        pub votes: BTreeMap<T, T>,
        /// Questions that won every required port in this slot.
        pub started: BTreeSet<T>,
        /// Uncommitted votes, counted by owner. Nothing may be sent on them.
        pub partial: BTreeSet<T>,
    }

    /// Replay one logical slot in order, without inspecting observations.
    /// Empty demands or duplicate question IDs invalidate the entire input.
    /// Supply only free owners that agreed to this generation and slot.
    /// Before starting a read the caller must enforce the same vote set,
    /// retain all committed claims, and retire even unsuccessful attempts.
    pub fn allocate<'a, T: Clone + Ord + 'a>(
        policy: Policy,
        ordered: impl IntoIterator<Item = &'a Demand<T>>,
        ready: &BTreeSet<T>,
    ) -> Option<Allocation<T>> {
        let mut winners = BTreeMap::new();
        let mut missing = BTreeMap::new();
        for (rank, request) in ordered.into_iter().enumerate() {
            if request.ports.is_empty()
                || missing
                    .insert(&request.question, request.ports.len())
                    .is_some()
            {
                return None;
            }
            for port in request.ports.iter().filter(|p| ready.contains(*p)) {
                let key = policy.key(rank, port == &request.member);
                let vote = winners.entry(port).or_insert((key, &request.question));
                if key < vote.0 {
                    *vote = (key, &request.question);
                }
            }
        }
        for (_, name) in winners.values() {
            *missing.get_mut(name)? -= 1;
        }
        let started: BTreeSet<T> = missing
            .into_iter()
            .filter(|(_, count)| *count == 0)
            .map(|(name, _)| name.clone())
            .collect();
        let partial = winners
            .iter()
            .filter(|(_, (_, name))| !started.contains(*name))
            .map(|(port, _)| (*port).clone())
            .collect();
        let votes = winners
            .into_iter()
            .map(|(port, (_, name))| (port.clone(), name.clone()))
            .collect();
        Some(Allocation {
            votes,
            started,
            partial,
        })
    }
}

#[cfg(feature = "alloc")]
pub use slot::{Allocation, Demand, allocate};
