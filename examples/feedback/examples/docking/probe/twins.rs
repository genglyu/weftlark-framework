//! Check a compact alternative physical input per abstention. The submitted
//! values cannot choose the controller, sample times, seed or outcome.
use super::{policies, probe, references, sim};
use std::io::{self, BufRead};
use weftlark::Grade::Unknown;

// Work out which error the alternative camera would require to display
// the original value. Check the error at exposure, not delivery.
fn compatible(seed: u64, old: &[sim::Frame], new: &[sim::Frame]) -> bool {
    let mut rng = sim::Rng(seed);
    let noise: [i32; sim::END + 1] = std::array::from_fn(|_| rng.integer(-1, 1));
    old.len() == new.len()
        && old.iter().zip(new).all(|(a, b)| {
            a.command == b.command
                && a.encoder == b.encoder
                && a.tick == b.tick
                && match (a.camera, b.camera) {
                    (None, None) => true,
                    (Some((i, x)), Some((j, y))) if i == j => {
                        (-1..=1).contains(&(noise[i] + i32::from(x) - i32::from(y)))
                    }
                    _ => false,
                }
        })
}

pub(super) fn check() -> io::Result<()> {
    let mut rows = io::stdin().lock().lines();
    if rows.next().transpose()?.as_deref()
        != Some("start,view,x,alpha,gain,drag,bias,scale,impulse,kick")
    {
        return Err(io::Error::other("missing twin header"));
    }
    let mut totals = [[0; 2]; 2];
    for (id, original) in sim::benchmark(true).into_iter().enumerate() {
        let trial = sim::run(original, policies::act2);
        let zero = references(original, &trial);
        let coast = trial.coast(original);
        let old = policies::judge2(&trial.frames);
        let combined = probe::judge(&trial.frames, &zero[2], &coast)
            .map_err(|_| io::Error::other("inconsistent original evidence"))?;
        for (i, (view, answer)) in [("strict", old), ("combined", combined)]
            .into_iter()
            .enumerate()
        {
            if answer != Unknown {
                continue;
            }
            let invalid =
                || io::Error::other(format!("missing or invalid {view} twin for start {id}"));
            let row = rows.next().transpose()?.ok_or_else(invalid)?;
            let mut cells = row.split(',');
            if cells.next().and_then(|s| s.parse::<usize>().ok()) != Some(id)
                || cells.next() != Some(view)
            {
                return Err(invalid());
            }
            let mut other = original;
            for col in [0, 1, 2, 3, 4, 5, 9, 10] {
                other[col] = cells
                    .next()
                    .and_then(|s| s.parse().ok())
                    .ok_or_else(invalid)?;
            }
            if cells.next().is_some() || !sim::admissible(other) {
                return Err(invalid());
            }
            let alt = sim::run(other, |past| trial.frames[past.len()].command);
            if alt.success() == trial.success()
                || !compatible(original[11] as u64, &trial.frames, &alt.frames)
                || (i == 1 && (alt.coast(other) != coast || references(other, &alt)[2] != zero[2]))
            {
                return Err(invalid());
            }
            totals[i][usize::from(alt.frames != trial.frames)] += 1;
        }
    }
    if rows.next().is_some() {
        return Err(io::Error::other("extra twin"));
    }
    for (view, [same, bounded]) in ["strict", "combined"].into_iter().zip(totals) {
        println!("{view} same_seed={same} bounded_only={bounded}");
    }
    Ok(())
}
