//! Abstraction 1. An offline review of a fixed, ordered sample. Do not feed
//! hindsight grades to a policy. A counterexample can refute sufficiency,
//! but no number of passing rows establishes coverage outside that sample.
use std::collections::{BTreeMap, BTreeSet};
use weftlark::{Grade, Id};

/// Optional lower-is-better objectives for comparable, exact observations.
/// A missing alternative has no established bound. A successful prediction
/// on the selected branch alone cannot establish that it was the best.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Objective<T> {
    AtMost(T),
    AnyMinimum,
    FirstMinimum,
}

impl<T: Ord> Objective<T> {
    /// Keep the original order of plans. A known better option suffices to
    /// refute a ranking even if the rest of the menu is only partly observed.
    pub fn grades(&self, values: &[Option<T>]) -> Vec<Grade> {
        let best = values
            .iter()
            .enumerate()
            .filter_map(|(i, v)| v.as_ref().map(|x| (x, i)))
            .min();
        let partial = values.iter().any(Option::is_none);
        values
            .iter()
            .enumerate()
            .map(|(i, v)| {
                let (Some(x), Some((minimum, first))) = (v.as_ref(), best) else {
                    return Grade::Unknown;
                };
                match self {
                    Self::AtMost(limit) if x > limit => Grade::Fail,
                    Self::AtMost(_) => Grade::Pass,
                    _ if x > minimum => Grade::Fail,
                    Self::FirstMinimum if i != first => Grade::Fail,
                    _ if partial => Grade::Unknown,
                    _ => Grade::Pass,
                }
            })
            .collect()
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Basis<'a> {
    pub task: &'a str,
    pub phase: &'a str,
    pub domain: &'a str,
    pub model: &'a str,
    pub epoch: &'a str,
    pub plans: Vec<&'a str>,
}

impl Basis<'_> {
    fn valid(&self) -> bool {
        let fields = [self.task, self.phase, self.domain, self.model, self.epoch];
        !self.plans.is_empty()
            && fields
                .into_iter()
                .chain(self.plans.iter().copied())
                .all(Id::is_token)
            && self.plans.iter().collect::<BTreeSet<_>>().len() == self.plans.len()
    }
}

#[derive(Debug, Clone)]
pub struct Row<'a> {
    /// Identity of the admissible pre-decision history, not the trial ID.
    pub seen: &'a str,
    /// Projection of that history, including any memory read by the selector.
    pub key: &'a str,
    /// Independently assessed counterfactuals in plan order.
    pub grades: Vec<Grade>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Common,
    Loss,
    Blind,
    NoPlan,
    Unknown,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Group<'a> {
    pub key: &'a str,
    pub count: usize,
    pub kind: Kind,
    pub common: Vec<&'a str>,
    /// For each column, the first refuting input row in the witness.
    pub against: Vec<Option<usize>>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Review<'a> {
    Reviewed(Vec<Group<'a>>),
    Stale,
    Outside,
    Unproved,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Basis,
    Rows,
    Projection,
}

// Stable first-occurrence order, even for interleaved groups. Never compare
// all pairs of rows. A three-way conflict may have no refuting pair.
fn partition<'a>(
    indices: impl IntoIterator<Item = usize>,
    key: impl Fn(usize) -> &'a str,
) -> Vec<Vec<usize>> {
    let mut bins: Vec<Vec<usize>> = Vec::new();
    let mut index = BTreeMap::new();
    for i in indices {
        let slot = index.entry(key(i)).or_insert_with(|| {
            bins.push(Vec::new());
            bins.len() - 1
        });
        bins[*slot].push(i);
    }
    bins
}

fn classify<'a>(rows: &[Row<'a>], group: &[usize], plans: &[&'a str]) -> Group<'a> {
    let common = |indices: &[usize], j| indices.iter().all(|&i| rows[i].grades[j] == Grade::Pass);
    let against = |indices: &[usize]| {
        (0..plans.len())
            .map(|j| {
                indices
                    .iter()
                    .copied()
                    .find(|&i| rows[i].grades[j] == Grade::Fail)
            })
            .collect::<Vec<_>>()
    };
    let mut answer = Group {
        key: rows[group[0]].key,
        count: group.len(),
        kind: Kind::Unknown,
        common: plans
            .iter()
            .enumerate()
            .filter_map(|(j, &p)| common(group, j).then_some(p))
            .collect(),
        against: against(group),
    };
    if !answer.common.is_empty() {
        answer.kind = Kind::Common;
        return answer;
    }
    if answer.against.contains(&None) {
        return answer;
    }
    if let Some(&i) = group
        .iter()
        .find(|&&i| rows[i].grades.iter().all(|&g| g == Grade::Fail))
    {
        answer.kind = Kind::NoPlan;
        answer.against.fill(Some(i));
        return answer;
    }
    let mut resolved = true;
    for view in partition(group.iter().copied(), |i| rows[i].seen) {
        if (0..plans.len()).any(|j| common(&view, j)) {
            continue;
        }
        resolved = false;
        let veto = against(&view);
        if !veto.contains(&None) && view.iter().all(|&i| rows[i].grades.contains(&Grade::Pass)) {
            answer.kind = Kind::Blind;
            answer.against = veto;
            return answer;
        }
    }
    if resolved {
        answer.kind = Kind::Loss;
    }
    answer
}

/// Check the complete table even on a stale request. The host verifies the
/// identities, applicability and original evidence before supplying them.
/// The returned plan names describe the sample only. There is no write path.
pub fn review<'a>(
    basis: &Basis<'a>,
    current: Option<&Basis<'_>>,
    scope: Grade,
    rows: &[Row<'a>],
) -> Result<Review<'a>, Error> {
    if !basis.valid() || current.is_some_and(|b| !b.valid()) {
        return Err(Error::Basis);
    }
    if rows.is_empty() {
        return Err(Error::Rows);
    }
    let mut observed = BTreeMap::new();
    for row in rows {
        if row.grades.len() != basis.plans.len()
            || !Id::is_token(row.seen)
            || !Id::is_token(row.key)
        {
            return Err(Error::Rows);
        }
        if observed
            .insert(row.seen, row.key)
            .is_some_and(|key| key != row.key)
        {
            return Err(Error::Projection);
        }
    }
    if current != Some(basis) {
        return Ok(Review::Stale);
    }
    match scope {
        Grade::Fail => return Ok(Review::Outside),
        Grade::Unknown => return Ok(Review::Unproved),
        Grade::Pass => {}
    }
    let groups = partition(0..rows.len(), |i| rows[i].key)
        .into_iter()
        .map(|group| classify(rows, &group, &basis.plans))
        .collect();
    Ok(Review::Reviewed(groups))
}
