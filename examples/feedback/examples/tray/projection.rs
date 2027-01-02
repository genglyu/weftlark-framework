//! Test-only projection of the profile vectors. Inputs use the test grammar.
use std::io::{self, BufRead};
use weftlark::Id;
use weftlark_supervision::reconsideration::*;

fn name(reply: Reply) -> &'static str {
    match reply {
        Reply::Hint => "hint",
        Reply::Budget => "budget",
        Reply::Defer => "defer",
        Reply::Recheck => "recheck",
        Reply::Recorded => "recorded",
        Reply::Cleared => "cleared",
        Reply::Invalid => "invalid",
        Reply::Obsolete => "obsolete",
    }
}

fn binding(s: Scope, field: &str) -> Option<Scope> {
    let x = Id::handle(9);
    Some(match field {
        "none" => return None,
        "receiver" => Scope { receiver: x, ..s },
        "question" => Scope { question: x, ..s },
        "method" => Scope { method: x, ..s },
        "context" => Scope { context: x, ..s },
        "epoch" => Scope { epoch: x, ..s },
        _ => panic!("unexpected scope change"),
    })
}

fn number(s: &str) -> u64 {
    s.parse().expect("unsigned test field")
}

fn history(line: &str) -> String {
    let scope = Scope {
        receiver: Id::handle(0),
        question: Id::handle(1),
        method: Id::handle(2),
        context: Id::handle(3),
        epoch: Id::handle(4),
    };
    let mut words = line.split_whitespace();
    let plan = Plan {
        scope,
        max_deferrals: number(words.next().unwrap()),
        ttl_ns: number(words.next().unwrap()),
    };
    let Ok(mut review) = Review::new(plan) else {
        return "invalid".into();
    };
    let mut answers = Vec::new();
    for word in words {
        let fields: Vec<_> = word.split(',').collect();
        let mut current = Some(scope);
        let event = match fields.as_slice() {
            ["x", _, field] => {
                current = binding(scope, field);
                Some(Event::Peer)
            }
            ["p", _] => Some(Event::Peer),
            ["o", _, seq, code] => match *code {
                "o" => Some(Guard::Optional),
                "p" => Some(Guard::Protected),
                "b" => Some(Guard::Unfunded),
                _ => None,
            }
            .map(|guard| Event::Offer {
                seq: number(seq),
                guard,
            }),
            ["l", _, seq, sample, code] => match *code {
                "f" => Some(Effect::Flat),
                "u" => Some(Effect::Useful),
                "?" => Some(Effect::Unknown),
                _ => None,
            }
            .map(|effect| Event::Local {
                seq: number(seq),
                sampled_ns: number(sample),
                effect,
            }),
            _ => None,
        };
        let reply = review.apply(
            current,
            number(fields[1]),
            event.unwrap_or(Event::Malformed),
        );
        answers.push(name(reply));
    }
    answers.join(" ")
}

pub fn check() -> io::Result<()> {
    for line in io::stdin().lock().lines() {
        println!("{}", history(&line?));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clock_regression_precedes_an_invalid_enum() {
        assert_eq!(history("2 5 p,5 o,4,1,z p,6"), "hint obsolete obsolete");
        assert_eq!(history("2 5 p,5 l,4,1,1,z"), "hint obsolete");
        assert_eq!(history("2 5 p,5 o,5,1,z p,6"), "hint invalid obsolete");
    }
}
