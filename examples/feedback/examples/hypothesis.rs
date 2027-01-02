//! Host projections for Hypothesis 1 tests, not a device or a model loader.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, Write};
use weftlark::{Grade, Id};
use weftlark_supervision::hypothesis::*;

fn grades(s: &str) -> Option<Vec<Grade>> {
    s.bytes()
        .map(|b| match b {
            b'p' => Some(Grade::Pass),
            b'f' => Some(Grade::Fail),
            b'u' => Some(Grade::Unknown),
            _ => None,
        })
        .collect()
}

fn names(tag: char, n: usize) -> Vec<Id> {
    (0..n)
        .map(|i| Id::new(&format!("{tag}{i:020}")).unwrap())
        .collect()
}

fn history(fields: &[&str]) -> Option<String> {
    let versions = names('v', fields.first()?.len() / 2);
    let starts = names('s', fields.len());
    let plan = Id::new("history").ok()?;
    let history = History {
        plan,
        starts: &starts,
        versions: &versions,
    };
    let mut rows = Vec::new();
    for (&start, field) in starts.iter().zip(fields) {
        if field.len() != 2 * versions.len() {
            return None;
        }
        let row: Vec<_> = versions
            .iter()
            .zip(grades(field)?.as_chunks::<2>().0)
            .map(|(&version, g)| ResultRow {
                plan,
                start,
                version,
                run: version,
                truth: g[0],
                verdict: g[1],
            })
            .collect();
        rows.push(row);
    }
    let r = history.compare(rows.iter().map(Vec::as_slice)).ok()?;
    Some(
        [
            r.prior_pass,
            r.new_pass,
            r.rescued,
            r.lost,
            r.lost_to_unknown,
            r.prior_confirmed,
            r.new_confirmed,
            r.added_confirmation,
            r.lost_confirmation,
            r.unresolved_to_pass,
        ]
        .map(|n| n.to_string())
        .join(" "),
    )
}

fn assess(fields: &[&str]) -> Option<String> {
    let (coverage, rest) = fields.split_first()?;
    let closed = match *coverage {
        "1" => true,
        "0" => false,
        _ => return None,
    };
    let cases = names('c', rest.len());
    let methods = names('m', rest.first()?.matches(':').count());
    let actions = [Id::new("continue").ok()?];
    let key = Key {
        question: Id::new("question").ok()?,
        snapshot: Id::new("snapshot").ok()?,
        phase: Id::new("phase").ok()?,
        roster: Id::new("roster").ok()?,
    };
    let plan = Plan {
        key,
        from_ns: 0,
        until_ns: 1,
        closed,
        cases: &cases,
        methods: &methods,
        actions: &actions,
    };
    let mut data = Vec::new();
    let mut exclusions = Vec::new();
    for field in rest {
        let mut parts = field.split(':');
        exclusions.push(match parts.next()? {
            "k" => None,
            "x" => Some(Id::new("witness").ok()?),
            _ => return None,
        });
        let mut row = Vec::new();
        for cell in parts {
            let [scope, fit, prediction, grade] = grades(cell)?[..] else {
                return None;
            };
            row.push((
                scope,
                fit,
                prediction,
                [Judgment {
                    action: actions[0],
                    grade,
                }],
            ));
        }
        if row.len() != methods.len() {
            return None;
        }
        data.push(row);
    }
    let claims: Vec<Vec<_>> = data
        .iter()
        .zip(&cases)
        .map(|(row, &case)| {
            row.iter()
                .zip(&methods)
                .map(
                    |(&(scope, fit, prediction, ref judgments), &method)| Claim {
                        case,
                        method,
                        record: method,
                        scope,
                        fit,
                        prediction,
                        judgments,
                    },
                )
                .collect()
        })
        .collect();
    let rows: Vec<_> = cases
        .iter()
        .zip(exclusions)
        .zip(&claims)
        .map(|((&id, excluded_by), claims)| Case {
            key,
            id,
            excluded_by,
            claims,
        })
        .collect();
    let (status, c) = plan
        .review(Some(key), 0, &rows, actions[0])
        .ok()?
        .summarize();
    Some(
        format!(
            "{status:?} {} {} {} {} {}",
            c.support, c.against, c.conflict, c.gap, c.excluded
        )
        .to_ascii_lowercase(),
    )
}

fn main() -> io::Result<()> {
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let line = line?;
        let fields: Vec<_> = line.split([' ', '\t']).filter(|s| !s.is_empty()).collect();
        let reply = match fields.as_slice() {
            ["H", rest @ ..] => assess(rest),
            ["L", rest @ ..] => history(rest),
            _ => None,
        };
        writeln!(out, "{}", reply.as_deref().unwrap_or("syntax"))?;
        out.flush()?;
    }
    Ok(())
}
