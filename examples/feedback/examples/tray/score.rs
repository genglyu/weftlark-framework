//! Only the offline evaluator can see unpurchased outcomes and the prior map.
use super::{api::COST, plant::Case, trial::Trial};

/// One entry per subset. A purchased operation cannot change if repeated.
pub struct Paths([(u16, u8); 64]);

impl Paths {
    pub fn new(case: Case) -> Self {
        let mut rows = [(u16::MAX, 0); 64];
        for set in 1usize..64 {
            let i = set.trailing_zeros() as usize;
            let (m, c) = rows[set & (set - 1)];
            rows[set] = (m & case.outcomes[i], c + COST[i]);
        }
        Self(rows)
    }

    fn viable(&self, mask: u16, budget: u8) -> bool {
        self.0
            .iter()
            .any(|&(m, c)| c <= budget && (mask & m).count_ones() == 1)
    }
}

pub struct Truth {
    paths: Paths,
    feasible: bool,
    insufficient: bool,
    restored: bool,
}

impl Truth {
    pub fn new(case: Case, original: Case) -> Self {
        let paths = Paths::new(case);
        let feasible = paths.viable(case.job.initial, case.job.budget);
        let insufficient = (case.job.initial & paths.0[63].0).count_ones() != 1;
        let old = original
            .outcomes
            .into_iter()
            .fold(original.job.initial, |m, r| m & r);
        Self {
            paths,
            feasible,
            insufficient,
            restored: feasible && old.count_ones() != 1,
        }
    }
}

#[derive(Default)]
pub struct Counts {
    n: usize,
    possible: usize,
    insufficient: usize,
    expensive: usize,
    ok: usize,
    early: usize,
    spent: usize,
    bill: usize,
    restored: usize,
    recovered: usize,
    gained: usize,
    lost: usize,
    inserted: usize,
    deferred: usize,
    first: usize,
    last: usize,
    calls: usize,
    extra_calls: usize,
}

impl Counts {
    pub fn add(&mut self, truth: &Truth, trial: &Trial, round: usize, baseline: bool) {
        self.n += 1;
        self.calls += trial.calls;
        self.extra_calls += trial.extra_calls;
        self.possible += usize::from(truth.feasible);
        self.insufficient += usize::from(truth.insufficient);
        self.expensive += usize::from(!truth.feasible && !truth.insufficient);
        self.bill += trial.bill;
        self.ok += usize::from(trial.done);
        self.first += usize::from(trial.done && round == 0);
        self.last += usize::from(trial.done && round == 7);
        self.restored += usize::from(truth.restored);
        self.recovered += usize::from(truth.restored && trial.done);
        self.gained += usize::from(!baseline && trial.done);
        self.lost += usize::from(baseline && !trial.done);
        self.inserted += usize::from(trial.decision.inserted);
        self.deferred += usize::from(trial.decision.deferred);
        if truth.feasible && !trial.done {
            if truth.paths.viable(trial.mask, trial.left) {
                self.early += 1;
            } else {
                self.spent += 1;
            }
        }
    }

    pub fn print(&self, key: &str, mentor: usize, tx: usize) {
        assert_eq!(self.ok + self.early + self.spent, self.possible);
        assert_eq!(self.possible + self.insufficient + self.expensive, self.n);
        let values = [
            self.n,
            self.possible,
            self.insufficient,
            self.expensive,
            self.ok,
            self.early,
            self.spent,
            self.restored,
            self.recovered,
            self.gained,
            self.lost,
            self.inserted,
            self.deferred,
            self.first,
            self.last,
            self.bill,
            mentor,
            tx,
            self.bill + mentor + tx,
            self.calls,
            self.extra_calls,
        ];
        println!("{key},{}", values.map(|v| v.to_string()).join(","));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::layout::scene_case;
    use crate::plant::Cell;
    #[test]
    fn opportunities_depend_on_the_original_case_and_current_budget() {
        let cell = Cell {
            bits: [1, 2, 0, 0, 0, 0],
            coarse: 8,
        };
        let original = scene_case(cell, 0, 9, 6, "same", 0);
        let changed = scene_case(cell, 0, 9, 6, "silent", 0);
        assert!(Truth::new(original, original).insufficient);
        assert!(Truth::new(changed, original).restored);
        let expensive = scene_case(cell, 3, 9, 6, "silent", 0);
        let t = Truth::new(expensive, original);
        assert!(!t.insufficient && !t.feasible);
    }
}
