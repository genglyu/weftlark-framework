//! Tray localization. All dimensions are small because this is an offline exercise.
pub const COST: [u8; 6] = [1, 2, 2, 3, 3, 4];
pub const LIMIT: u8 = 15;
pub const MESSAGE_BYTES: usize = 512;
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Job {
    pub camera: u8,
    pub station: u8,
    pub lane: u8,
    pub fixture: u8,
    pub initial: u16,
    pub budget: u8,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Step {
    pub op: u8,
    pub reading: u16,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Choice {
    Inspect(u8),
    Locate(u8),
    Assist,
    #[expect(
        dead_code,
        reason = "Both frozen candidates picked assistance over stopping"
    )]
    Stop,
}

/// Candidates receive only the declared job, purchased observations, their own
/// decision, and an optional single message from another instance.
pub trait Strategy: Default {
    fn choose(&self, job: Job, history: &[Step]) -> Choice;
    fn finish(&mut self, job: Job, history: &[Step], result: Choice);
    fn send(&self) -> Vec<u8>;
    fn receive(&mut self, data: &[u8]);
}
