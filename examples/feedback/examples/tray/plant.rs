use crate::api::*;
pub struct Rng(pub u64);
impl Rng {
    pub fn draw(&mut self, n: usize) -> usize {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        ((z ^ (z >> 31)) % n as u64) as usize
    }
    pub fn shuffle<T>(&mut self, x: &mut [T]) {
        for i in (1..x.len()).rev() {
            x.swap(i, self.draw(i + 1));
        }
    }
}
pub const SITES: usize = 24;
#[derive(Clone, Copy)]
pub struct Cell {
    pub bits: [u8; 6],
    pub coarse: u8,
}
#[derive(Clone, Copy)]
pub struct Case {
    pub job: Job,
    pub target: u8,
    pub outcomes: [u16; 6],
}
pub fn field(seed: u64) -> [Cell; SITES] {
    let mut r = Rng(seed);
    let mut types: [usize; SITES] = std::array::from_fn(|i| i % 6);
    r.shuffle(&mut types);
    std::array::from_fn(|i| {
        let mut dates = [1, 2, 4, 8];
        r.shuffle(&mut dates);
        let [x, y, z, coarse] = dates;
        let mut bits = match types[i] {
            0 => [x, y, x | y, 0, 0, x],
            1 => [x, x, y, 0, 0, 0],
            2 => [x, y, z, 0, 0, 0],
            3 => [x | y, x, z, x, 0, 0],
            4 => [x, y, z, x | y, y, z],
            _ => [x | z, y | z, y, x, 0, 0],
        };
        r.shuffle(&mut bits);
        Cell { bits, coarse }
    })
}
pub fn read(slot: u8, bits: u8) -> u16 {
    (0..16u8)
        .filter(|&j| (slot ^ j) & bits == 0)
        .fold(0, |s, i| s | (1 << i))
}
pub fn observe(c: Cell, site: usize, slot: u8, camera: u8, fixture: u8, budget: u8) -> Case {
    Case {
        job: Job {
            camera,
            station: (site / 3) as u8,
            lane: (site % 3) as u8,
            fixture,
            initial: read(slot, c.coarse),
            budget,
        },
        target: slot,
        outcomes: c.bits.map(|m| read(slot, m)),
    }
}
