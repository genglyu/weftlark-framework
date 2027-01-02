use super::{api::*, audit::Audit, plant::Case};

#[derive(Default)]
pub struct Decision {
    pub prefix: Option<usize>,
    pub offer: Option<u8>,
    pub inserted: bool,
    pub gain: bool,
    pub deferred: bool,
}

pub struct Trial {
    pub calls: usize,
    pub extra_calls: usize,
    pub ops: String,
    pub answer: String,
    pub decision: Decision,
    pub done: bool,
    pub bill: usize,
    pub mask: u16,
    pub left: u8,
}

fn scan(mask: u16, left: u8, n: usize, spend: bool) -> Choice {
    if mask.count_ones() == 1 && (!spend || left == 0) {
        Choice::Locate(mask.trailing_zeros() as u8)
    } else if n < COST.len() && COST[n] <= left {
        Choice::Inspect(n as u8)
    } else if spend && left > 0 {
        Choice::Inspect(0)
    } else {
        Choice::Assist
    }
}

/// All three copied-program arms log an eligible opportunity. Only the two
/// post-study arms may intervene. No extra step is free.
pub fn run(
    agent: &mut impl Strategy,
    case: Case,
    mode: &str,
    seen: bool,
    mut audit: Option<&mut Audit>,
) -> Trial {
    let job = case.job;
    let mut left = job.budget;
    let mut steps = Vec::new();
    let mut mask = job.initial;
    let mut ops = String::new();
    let mut decision = Decision::default();
    let mut calls = 0;
    let mut extra_calls = 0;
    loop {
        let mut choice = match mode {
            "lazy" => Choice::Assist,
            "stale" if !seen => Choice::Assist,
            "scan" | "stale" | "spend" => scan(mask, left, steps.len(), mode == "spend"),
            _ => {
                calls += 1;
                let answer = agent.choose(job, &steps);
                // Negative control. No fresh read, search depth or internal state
                // change. Extra computation is reported separately from work.
                if answer == Choice::Assist && matches!(mode, "solo" | "shared") {
                    for _ in 0..3 {
                        extra_calls += 1;
                        assert_eq!(agent.choose(job, std::hint::black_box(&steps)), answer);
                    }
                }
                answer
            }
        };
        let mut extra = false;
        if choice == Choice::Assist
            && decision.prefix.is_none()
            && let Some(a) = audit.as_deref_mut()
        {
            decision.prefix = Some(steps.len());
            decision.offer = a.oldest(job, &steps, left);
            if mode != "shared"
                && let Some(op) = decision.offer
            {
                if let Some(k) = a.propose(job, op) {
                    decision.inserted = true;
                    extra = true;
                    choice = Choice::Inspect(k);
                } else {
                    decision.deferred = true;
                }
            }
        }
        if let Choice::Inspect(op) = choice {
            let i = usize::from(op);
            left = left.checked_sub(COST[i]).expect("unfunded check");
            let reading = case.outcomes[i];
            let narrowed = mask & reading != mask;
            if extra {
                decision.gain = narrowed;
            }
            if let Some(a) = audit.as_deref_mut() {
                a.read(job, op, extra, narrowed);
            }
            mask &= reading;
            steps.push(Step { op, reading });
            ops.push((b'0' + op) as char);
            continue;
        }
        if !matches!(mode, "scan" | "stale" | "spend" | "lazy") {
            agent.finish(job, &steps, choice);
        }
        let (answer, charge) = match choice {
            Choice::Locate(g) => {
                assert_eq!(g, case.target, "wrong location");
                assert_eq!(mask, 1 << g, "unproved location");
                (format!("L{g}"), 0)
            }
            Choice::Assist => ("A".into(), 4),
            Choice::Stop => ("S".into(), 8),
            _ => unreachable!(),
        };
        return Trial {
            calls,
            extra_calls,
            ops,
            answer,
            decision,
            done: matches!(choice, Choice::Locate(_)),
            bill: usize::from(job.budget - left) + charge,
            mask,
            left,
        };
    }
}
