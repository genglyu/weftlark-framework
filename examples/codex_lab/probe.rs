//! Shared by the optional host regression and the freestanding cross-target probe.
#[path = "replay.rs"]
mod slides;
use weftlark::Id;

fn id(name: &str) -> Id {
    Id::new(name).unwrap()
}

#[inline(never)]
pub fn slide_memory(mode: i32) -> i32 {
    // SharpaWave-lab's reviewed selection 71a825f4, synthetic sensor inputs.
    // The executable contains neither the author's source nor a JSON parser.
    let table: slides::memory::Table = [
        [88, 86],
        [175, 170],
        [175, 173],
        [175, 170],
        [315, 246],
        [522, 450],
        [588, 584],
        [590, 581],
        [662, 602],
        [808, 701],
        [899, 845],
        [915, 914],
        [927, 912],
        [960, 926],
        [988, 958],
        [999, 989],
        [1000, 1000],
        [1000, 1000],
        [1000, 1000],
        [1000, 1000],
    ];
    let goal = [12000, -9000];
    let mut samples = [Some([0, 0]); 20];
    samples[17..].fill(Some(goal));
    if mode == 2 {
        samples[16] = Some(goal);
        samples[19] = Some([12_150, -9_000]);
        let player = slides::memory::Player::new(table, goal)
            .unwrap()
            .with_watch();
        let out = slides::drive(player, |i| Some(samples[i]), |w| w.seq <= 19).unwrap();
        assert_eq!(out.request, Some(id("last_projection")));
        return out.writes().len() as i32;
    }
    let missing = mode == 1;
    if missing {
        samples[4] = None;
    }
    let end = if missing { 5 } else { 20 };
    let out = slides::play(table, goal, &samples[..end]).unwrap();
    assert_eq!(out.writes()[0], [1060, -770]);
    if missing {
        assert_eq!(out.request, Some(id("no_state")));
    } else {
        assert_eq!(out.request, None);
        assert_eq!(out.writes()[19], goal);
    }
    out.writes().len() as i32
}

#[test]
fn slide_memory_without_allocator() {
    assert_eq!(slide_memory(0), 20);
    assert_eq!(slide_memory(1), 4);
    assert_eq!(slide_memory(2), 19);
}
