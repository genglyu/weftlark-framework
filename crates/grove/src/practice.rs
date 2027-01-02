//! Small deterministic worlds can be explored using only observations and
//! externally judged episode ends. No world, reward function or action is built in.
//! Run offline, with a host-imposed trial budget. A proposed route may splice
//! different episodes. Replay it in full before evaluating on new starts.

use std::collections::{BTreeMap, BTreeSet, VecDeque};

/// Evidence for one observed state and action in one fixed scope.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Evidence<S> {
    Next(S),
    /// The host checked task completion and any required exit independently.
    Complete,
    Failed,
    Unknown,
}

/// A changed outcome for the same key invalidates that edge for this scope.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Update {
    Added,
    Repeated,
    Conflict,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Goal {
    /// Find the first still untried observation-action pair.
    Explore,
    /// Follow only demonstrated transitions to a verified terminal action.
    Reuse,
}

/// Action indices belong to one fixed ordered menu. Include changes of available
/// operations in the state key and filter impermissible actions before practice.
/// Use a new graph when the menu, observation model, body or grading changes.
pub struct Practice<S> {
    actions: usize,
    // Missing entry = untried. None = conflicting observations, latched.
    edges: BTreeMap<S, BTreeMap<usize, Option<Evidence<S>>>>,
}

impl<S: Clone + Ord> Practice<S> {
    pub fn new(actions: usize) -> Self {
        Self {
            actions,
            edges: BTreeMap::new(),
        }
    }

    /// An index outside the menu is rejected without modifying the graph.
    /// If the host simply ran out of time, do not infer a terminal transition.
    pub fn record(&mut self, state: S, action: usize, outcome: Evidence<S>) -> Option<Update> {
        use std::collections::btree_map::Entry;
        if action >= self.actions {
            return None;
        }
        Some(match self.edges.entry(state).or_default().entry(action) {
            Entry::Vacant(slot) => {
                slot.insert(Some(outcome));
                Update::Added
            }
            Entry::Occupied(mut slot) if slot.get().as_ref() != Some(&outcome) => {
                slot.insert(None);
                Update::Conflict
            }
            _ => Update::Repeated,
        })
    }

    /// Breadth first, with stable menu order for ties. Returns the next index
    /// and number of steps through the terminal edge or first untried edge.
    /// None reports a limit of the observed graph, not impossibility in the world.
    pub fn suggest(&self, start: &S, goal: Goal) -> Option<(usize, usize)> {
        let mut seen = BTreeSet::from([start]);
        let mut queue = VecDeque::from([(start, None, 0usize)]);
        while let Some((state, first, depth)) = queue.pop_front() {
            let row = self.edges.get(state);
            for action in 0..self.actions {
                let first = first.unwrap_or(action);
                match row.and_then(|r| r.get(&action)) {
                    None if goal == Goal::Explore => return Some((first, depth + 1)),
                    Some(Some(Evidence::Complete)) if goal == Goal::Reuse => {
                        return Some((first, depth + 1));
                    }
                    Some(Some(Evidence::Next(next))) if seen.insert(next) => {
                        queue.push_back((next, Some(first), depth + 1));
                    }
                    _ => {}
                }
            }
        }
        None
    }

    /// Compile only the demonstrated routes from the requested roots. Every
    /// root must have a route. Unvisited and exploratory states stay absent.
    pub fn candidate(&self, roots: &[S]) -> Option<BTreeMap<S, usize>> {
        let mut rules = BTreeMap::new();
        for root in roots {
            let mut state = root;
            while !rules.contains_key(state) {
                let (action, _) = self.suggest(state, Goal::Reuse)?;
                rules.insert(state.clone(), action);
                match self.edges.get(state)?.get(&action)?.as_ref()? {
                    Evidence::Next(next) => state = next,
                    Evidence::Complete => break,
                    _ => return None,
                }
            }
        }
        Some(rules)
    }
}

#[cfg(test)]
mod tests {
    use super::{Evidence::*, Goal::*, Practice, Update::*};

    #[test]
    fn cycles_and_unknown_exits_are_not_solutions() {
        let mut p = Practice::new(2);
        assert_eq!(p.record('a', 2, Complete), None);
        assert_eq!(p.record('a', 0, Next('a')), Some(Added));
        p.record('a', 1, Next('b'));
        p.record('b', 0, Unknown);
        assert_eq!(p.suggest(&'a', Explore), Some((1, 2)));
        p.record('b', 1, Failed);
        assert_eq!(p.suggest(&'a', Explore), None);
        assert_eq!(p.candidate(&['a']), None);
    }

    #[test]
    fn a_conflict_survives_a_repeat_and_spares_independent_paths() {
        let mut p = Practice::new(2);
        p.record(0, 0, Next(1));
        p.record(0, 1, Next(2));
        p.record(1, 0, Complete);
        p.record(2, 1, Complete);
        assert_eq!(p.record(1, 0, Complete), Some(Repeated));
        assert_eq!(p.suggest(&0, Reuse), Some((0, 2)));
        assert_eq!(p.record(1, 0, Failed), Some(Conflict));
        assert_eq!(p.record(1, 0, Complete), Some(Conflict));
        assert_eq!(p.suggest(&0, Reuse), Some((1, 2)));
        assert_eq!(p.candidate(&[0, 1]), None);
        assert_eq!(
            p.candidate(&[0]).unwrap().into_iter().collect::<Vec<_>>(),
            [(0, 1), (2, 1)]
        );
    }
}
