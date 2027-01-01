//! Task-relative self-assessment over a frozen, finite set of possibilities.
//!
//! A column is one *same* plan, including its available feedback. A row is
//! one still possible situation, not a vote. Nothing here establishes model
//! coverage, the provenance of a reading, or authority to observe or act.
//! See protocol/examples/decisions/self-model.md for the host's obligations.
use crate::Grade;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Decision {
    /// First column proved for every remaining row.
    Common(usize),
    /// Every listed plan was refuted, and the scoped menu was exhaustive.
    Excluded,
    /// No common witness. The host may need a new view, more computation,
    /// a different menu or help. A solver timeout is never a refutation.
    Unknown,
    /// The received report matches no prediction. Recheck the model and evidence.
    Conflict,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Reading {
    pub view: usize,
    pub report: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Suggestion {
    pub view: usize,
    /// Largest number of remaining rows on an undecided branch. Zero means
    /// every modeled report would settle this question, possibly by exclusion.
    pub worst: usize,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Review {
    pub decision: Decision,
    pub remaining: usize,
    /// Situations with no positive witness and at least one unknown grade.
    /// Even perfect identification of such a row cannot finish the decision.
    pub unproved: usize,
    /// Situations where all attempts failed but the menu is still open.
    pub unexplored: usize,
    /// Only for a preview with no common plan and no decisive exclusion.
    pub suggestion: Option<Suggestion>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Menu,
    View,
    Reading,
}

fn decide<'a>(complete: bool, rows: impl Iterator<Item = &'a [Grade]> + Clone) -> Review {
    let mut remaining = 0;
    let mut unproved = 0;
    let mut refuted = 0;
    for row in rows.clone() {
        remaining += 1;
        if !row.contains(&Grade::Pass) {
            if row.contains(&Grade::Unknown) {
                unproved += 1;
            } else {
                refuted += 1;
            }
        }
    }
    let decision = if remaining == 0 {
        Decision::Conflict
    } else if complete && refuted == remaining {
        Decision::Excluded
    } else if unproved + refuted > 0 {
        Decision::Unknown
    } else {
        // Each row has a witness. The same column must witness all of them.
        rows.clone()
            .next()
            .and_then(|first| (0..first.len()).find(|&i| rows.clone().all(|r| r[i] == Grade::Pass)))
            .map_or(Decision::Unknown, Decision::Common)
    };
    Review {
        decision,
        remaining,
        unproved,
        unexplored: if complete { 0 } else { refuted },
        suggestion: None,
    }
}

/// Compare equal-cost views for one additional observation, or interpret
/// an actual report. Supply only current, admissible alternatives. The host
/// binds column meanings, row identities and view order across both calls.
///
/// `rows[world][plan]` is a grade for this task. `views[view][world]` lists
/// all possible discrete instrument reports, including modeled ambiguity.
/// `complete` refers only to the scoped menu, never to model calibration.
/// Arrays, borrowed slices and owned vectors can all back the same input.
/// No allocation. Intended for planning, not the final write path.
pub fn assess<R, V, T>(
    complete: bool,
    rows: &[R],
    views: &[V],
    observed: Option<Reading>,
) -> Result<Review, Error>
where
    R: AsRef<[Grade]>,
    V: AsRef<[T]>,
    T: AsRef<[u32]>,
{
    let width = rows.first().ok_or(Error::Menu)?.as_ref().len();
    if width == 0 || rows.iter().any(|r| r.as_ref().len() != width) {
        return Err(Error::Menu);
    }
    for view in views.iter().map(AsRef::as_ref) {
        if view.len() != rows.len()
            || view.iter().any(|set| {
                let values = set.as_ref();
                values.is_empty()
                    || values
                        .iter()
                        .enumerate()
                        .any(|(i, n)| values[..i].contains(n))
            })
        {
            return Err(Error::View);
        }
    }

    let branch = |view: &[T], report| {
        let matches = rows
            .iter()
            .zip(view)
            .filter(|(_, set)| set.as_ref().contains(&report))
            .map(|(row, _)| row.as_ref());
        decide(complete, matches)
    };
    if let Some(r) = observed {
        let view = views.get(r.view).ok_or(Error::Reading)?.as_ref();
        return Ok(branch(view, r.report));
    }

    let mut result = decide(complete, rows.iter().map(AsRef::as_ref));
    if result.decision != Decision::Unknown {
        return Ok(result);
    }
    let mut best = rows.len();
    for (index, view) in views.iter().map(AsRef::as_ref).enumerate() {
        let mut worst = 0;
        'outcomes: for (i, reports) in view.iter().enumerate() {
            for &report in reports.as_ref() {
                if view[..i].iter().any(|s| s.as_ref().contains(&report)) {
                    continue;
                }
                let verdict = branch(view, report);
                if verdict.decision == Decision::Unknown {
                    worst = worst.max(verdict.remaining);
                    if worst >= best {
                        break 'outcomes;
                    }
                }
            }
        }
        if worst < best {
            best = worst;
            result.suggestion = Some(Suggestion { view: index, worst });
            if best == 0 {
                break;
            }
        }
    }
    Ok(result)
}
