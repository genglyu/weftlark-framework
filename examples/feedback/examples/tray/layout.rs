use crate::plant::*;
pub const MAPS: usize = 16;
pub const SEED: u64 = 0x7024d6f35128a9bd;
pub const REPLICATE: u64 = 0xb73fd86827679d20;
pub const SCENES: [&str; 9] = [
    "same", "camera", "swap", "fixture", "silent", "later", "label", "loss", "budget",
];
pub const BUDGETS: [u8; 2] = [6, 15];
pub const MODES: [&str; 8] = [
    "cold", "solo", "shared", "frozen", "stale", "scan", "spend", "lazy",
];
pub fn mentor_budget(budget: u8, scene: &str) -> u8 {
    if scene == "budget" {
        21 - budget
    } else {
        budget
    }
}
pub fn orders(seed: u64, map: usize, robot: Option<usize>, rounds: usize) -> Vec<(usize, u8)> {
    let mut rng = Rng(seed ^ map as u64 ^ robot.map_or(0x11110000, |j| 0x22220000 + j as u64));
    let mut sites: [usize; SITES] = std::array::from_fn(|i| i);
    let mut out = Vec::with_capacity(rounds * SITES);
    for _ in 0..rounds {
        rng.shuffle(&mut sites);
        for i in sites {
            out.push((i, rng.draw(16) as u8));
        }
    }
    out
}
pub fn scene_case(
    mut c: Cell,
    site: usize,
    slot: u8,
    budget: u8,
    scene: &str,
    round: usize,
) -> Case {
    let camera = u8::from(matches!(scene, "camera" | "label"));
    let fixture = u8::from(scene == "fixture");
    let all = c.bits.iter().fold(0, |a, &b| a | b);
    let missing = 15 & !(all | c.coarse);
    if scene == "camera" || scene == "swap" {
        c.bits.rotate_left(1 + site % 5);
    }
    if (scene == "silent" || scene == "fixture" || (scene == "later" && round >= 4)) && missing != 0
    {
        let n = c.bits.iter().filter(|&&b| b == 0).count();
        *c.bits
            .iter_mut()
            .filter(|b| **b == 0)
            .nth(site % n)
            .unwrap() = missing;
    }
    if scene == "loss" {
        let bit = 1 << all.trailing_zeros();
        for b in &mut c.bits {
            *b &= !bit;
        }
    }
    observe(c, site, slot, camera, fixture, budget)
}
pub fn practice() {
    println!("camera,station,lane,fixture,initial,budget,r0,r1,r2,r3,r4,r5");
    let mut rng = Rng(0x96b317c2);
    for group in 0..4 {
        let map = field(0xb11534d8 ^ group);
        let mut sites: [usize; SITES] = std::array::from_fn(|i| i);
        for round in 0..8 {
            rng.shuffle(&mut sites);
            for &i in &sites {
                let c = observe(
                    map[i],
                    i,
                    rng.draw(16) as u8,
                    (group / 2) as u8,
                    (group % 2) as u8,
                    if round % 2 == 0 { 15 } else { 6 },
                );
                let j = c.job;
                println!(
                    "{},{},{},{},{},{},{}",
                    j.camera,
                    j.station,
                    j.lane,
                    j.fixture,
                    j.initial,
                    j.budget,
                    c.outcomes.map(|x| x.to_string()).join(",")
                );
            }
        }
    }
}
