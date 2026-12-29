//! LocalSkill for the specific two-slide experiment. Per-tick work uses only
//! fixed storage, checked inputs and integer arithmetic. Never loads source code.
use weftlark::*;

pub const PERIOD: u64 = 50_000_000;
pub const STEPS: usize = 20;
pub type Table = [[u16; 2]; STEPS];
pub type Layout = Inline<2>;

pub struct Player {
    table: Table,
    goal: [i32; 2],
    watch: bool,
    last_position: Option<(usize, [i32; 2])>,
}

// These warnings are local heuristics for 50 ms ticks and a 10 µm sensor grid.
// The velocity test uses an interval average. The forecast assumes constant
// velocity over one more sample. Neither certifies an instantaneous bound.
fn warning(i: usize, q: [i32; 2], prev: [i32; 2], goal: [i32; 2]) -> Option<&'static str> {
    // The caller has already bounded q, prev and goal by 32 mm.
    if (0..2).any(|j| q[j].abs_diff(goal[j]) + 5 > 300) {
        return Some("position_margin");
    }
    if (0..2).any(|j| q[j].abs_diff(prev[j]) + 10 > 200) {
        return Some("motion_margin");
    }
    if i == STEPS - 1 && (0..2).any(|j| (2 * q[j] - prev[j]).abs_diff(goal[j]) + 15 > 300) {
        return Some("last_projection");
    }
    None
}

// Scale by a gain in thousandths, rounding to the nearest 10 µm, ties to even.
// Constructor bounds keep the signed product within ±18,000,000.
fn position(goal: i32, gain: u16) -> i32 {
    let product = goal * i32::from(gain);
    let lower = product.div_euclid(10_000);
    let remainder = product.rem_euclid(10_000);
    let up = remainder > 5000 || (remainder == 5000 && lower % 2 != 0);
    (lower + i32::from(up)) * 10
}

impl Player {
    pub fn new(table: Table, goal: [i32; 2]) -> Option<Self> {
        if goal.iter().any(|x| x.unsigned_abs() > 15_000)
            || table.iter().flatten().any(|&v| v > 1200)
            || table[STEPS - 4..] != [[1000, 1000]; 4]
        {
            return None;
        }
        Some(Self {
            table,
            goal,
            watch: false,
            last_position: None,
        })
    }

    pub fn with_watch(mut self) -> Self {
        self.watch = true;
        self
    }
}

impl LocalSkill<Layout> for Player {
    fn identity(&self) -> Skill {
        Skill {
            name: Id::new("position").unwrap(),
            revision: Id::new(if self.watch {
                "rust-watch.1"
            } else {
                "rust-replay.1"
            })
            .unwrap(),
            mode: Id::new("position").unwrap(),
            criterion: Id::new("settle.1").unwrap(),
        }
    }

    fn decide(&mut self, f: Frame<'_, Layout>) -> Choice<Layout> {
        // This fixture never resumes after requesting help.
        if f.advice.is_some() || f.last_request != 0 {
            return Choice::None;
        }
        let i = f.last_seq as usize;
        if i >= STEPS {
            return Choice::Finish;
        }
        let ask = |reason| {
            Choice::Ask(Ask {
                request: 1,
                reason: Id::new(reason).unwrap(),
                until_ns: (STEPS as u64 + 2) * PERIOD,
            })
        };
        if f.profile.tick_ns != PERIOD || f.now != i as u64 * PERIOD {
            return ask("timing");
        }
        // A retained measurement may be within the resource TTL while already
        // too old for this monitor, which requires a new sample on every tick.
        let Some(o) = f.observation.filter(|o| {
            o.clear && o.stamp.sampled_ns == f.now && o.stamp.error_ns == 0 && o.values.len() == 2
        }) else {
            return ask("no_state");
        };
        let q = o.values.as_slice();
        if q.iter().any(|x| x.unsigned_abs() > 32_000) {
            return ask("travel");
        }
        if i > STEPS - 4 && q.iter().zip(self.goal).any(|(&x, g)| x.abs_diff(g) > 300) {
            return ask("unsettled");
        }
        if self.watch && i >= STEPS - 4 {
            let point = [q[0], q[1]];
            let previous = self.last_position.replace((i, point));
            if i > STEPS - 4 {
                let Some((_, prior)) = previous.filter(|(tick, _)| *tick + 1 == i) else {
                    return ask("no_state");
                };
                if let Some(reason) = warning(i, point, prior, self.goal) {
                    return ask(reason);
                }
            }
        }
        let row = self.table[i];
        let targets = [
            position(self.goal[0], row[0]),
            position(self.goal[1], row[1]),
        ];
        Choice::Propose(Proposal {
            seq: f.last_seq + 1,
            sample: o.sample,
            expires_ns: f.now + 2 * PERIOD,
            values: Axes::from_slice(&targets).unwrap(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ties_go_to_even_in_both_directions() {
        for sign in [-1, 1] {
            assert_eq!(position(5 * sign, 1000), 0);
            assert_eq!(position(15 * sign, 1000), 20 * sign);
            assert_eq!(position(25 * sign, 1000), 20 * sign);
            assert_eq!(position(15_000 * sign, 1200), 18_000 * sign);
        }
    }

    #[test]
    fn invalid_goal_gain_or_tail_is_refused() {
        let mut table = [[1000; 2]; STEPS];
        assert!(Player::new(table, [i32::MIN, 1]).is_none());
        table[0][0] = 1201;
        assert!(Player::new(table, [0, 0]).is_none());
        table[0][0] = 1200;
        assert!(Player::new(table, [0, 0]).is_some());
        table[STEPS - 4][1] = 999;
        assert!(Player::new(table, [0, 0]).is_none());
    }

    #[test]
    fn watch_uses_quantization_on_both_axes_and_only_projects_the_final_step() {
        let goal = [0, 0];
        for sign in [-1, 1] {
            let a = [sign * 300, 0];
            assert_eq!(warning(17, a, a, goal), Some("position_margin"));
            let b = [0, sign * 200];
            assert_eq!(warning(17, b, goal, goal), Some("motion_margin"));
            assert_eq!(warning(17, [0, sign * 190], goal, goal), None);
            let c = [0, sign * 150];
            assert_eq!(warning(18, c, goal, goal), None);
            assert_eq!(warning(19, c, goal, goal), Some("last_projection"));
            assert_eq!(warning(19, [0, sign * 140], goal, goal), None);
        }
    }
}
