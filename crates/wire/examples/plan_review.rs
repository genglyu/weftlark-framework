//! Offline geometric review of an untrusted polyline. No command or permit output.
#![forbid(unsafe_code)]

use serde_json::{Value, json};
use weftlark_wire::lock::{hash, hex};
use weftlark_wire::parse::parse;

type Point = [i64; 2];
const START: Point = [0, 0];
const GOAL: Point = [100, 0];
const SEGMENT_MS: u64 = 100;
const MAX_POINTS: usize = 16; // Local review budget, not a protocol dimension.
const MAX_BYTES: usize = 1024;

#[derive(Clone, Copy)]
struct Scene {
    // Trusted simulator inputs. Never taken from a proposed plan.
    obstacle_mm: Point,
    tracking_bound_mm: Option<u32>,
    valid_until_ms: u64,
}

fn decode(bytes: &[u8]) -> Option<Vec<Point>> {
    if bytes.len() > MAX_BYTES {
        return None;
    }
    let plan = parse(&mut bytes.to_vec())?;
    let path = plan.get("to_mm")?.as_array()?;
    if plan.as_object()?.len() != 2
        || plan.get("skill")? != "slide.xy.1"
        || !(1..=MAX_POINTS).contains(&path.len())
    {
        return None;
    }
    path.iter()
        .map(|v| {
            let [x, y] = v.as_array()?.as_slice() else {
                return None;
            };
            Some([x.as_i64()?, y.as_i64()?])
        })
        .collect()
}

// In this example the centre stays in a 200 mm square. The centre restriction
// already accounts for tool size and uncertainty at the edge of the workcell.
fn inside([x, y]: Point) -> bool {
    (-100..=100).contains(&x) && (-100..=100).contains(&y)
}

// Exact closest point on the whole closed segment. Coordinates have first been
// bounded by inside(). At equality the tool touches the exclusion disk.
fn intersection(a: Point, b: Point, c: Point, radius: i128) -> Option<(i64, i64)> {
    let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
    let (cx, cy) = (c[0] - a[0], c[1] - a[1]);
    let den = (dx * dx + dy * dy).max(1);
    let num = (cx * dx + cy * dy).clamp(0, den);
    let x = i128::from(cx * den - dx * num);
    let y = i128::from(cy * den - dy * num);
    (x * x + y * y <= (radius * i128::from(den)).pow(2)).then_some((num, den))
}

fn review(bytes: &[u8], scene: Scene, now_ms: u64) -> Value {
    let report = |verdict: &str, reason: &str, detail: Value| {
        json!({
            "proposal":hex(&hash(bytes)), "rule":"slide.xy.review.1",
            "scene":{"obstacle_mm":scene.obstacle_mm, "tracking_bound_mm":scene.tracking_bound_mm,
                     "valid_until_ms":scene.valid_until_ms}, "checked_ms":now_ms,
            "verdict":verdict, "reason":reason, "detail":detail,
            "permit":false, "actual":null
        })
    };
    let Some(path) = decode(bytes) else {
        return report("fail", "invalid_plan", Value::Null);
    };
    if path.last() != Some(&GOAL) || !path.iter().copied().all(inside) {
        return report("fail", "goal_or_workspace", Value::Null);
    }
    let Some(error) = scene.tracking_bound_mm.filter(|&e| e <= 5) else {
        return report("unknown", "tracking_bound", Value::Null);
    };
    if !inside(scene.obstacle_mm) {
        return report("unknown", "scene_out_of_scope", Value::Null);
    }
    // Assume at most 2 ms to start and one fixed interval per segment.
    let end = now_ms.checked_add(2 + SEGMENT_MS * path.len() as u64);
    if end.is_none_or(|t| t >= scene.valid_until_ms) {
        return report("unknown", "coverage", json!({"end_bound_ms":end}));
    }
    let radius = 10 + 4 + i128::from(error); // obstacle + tool + deviation
    let mut from = START;
    for (i, to) in path.into_iter().enumerate() {
        if let Some((num, den)) = intersection(from, to, scene.obstacle_mm, radius) {
            return report(
                "fail",
                "exclusion",
                json!({"segment":i, "from_mm":from, "to_mm":to,
                       "closest_fraction":[num,den], "excluded_radius_mm":radius}),
            );
        }
        from = to;
    }
    report(
        "pass",
        "geometry_and_time_only",
        json!({"end_bound_ms":end, "excluded_radius_mm":radius}),
    )
}

const SCENE: Scene = Scene {
    obstacle_mm: [50, 0],
    tracking_bound_mm: Some(1),
    valid_until_ms: 400,
};

fn main() {
    let direct = br#"{"skill":"slide.xy.1","to_mm":[[100,0]]}"#;
    let detour = br#"{"skill":"slide.xy.1","to_mm":[[0,20],[100,20],[100,0]]}"#;
    let changed = Scene {
        obstacle_mm: [50, 10],
        ..SCENE
    };
    for result in [
        review(direct, SCENE, 0),
        review(detour, SCENE, 0),
        review(detour, changed, 0),
        review(detour, SCENE, 98),
    ] {
        println!("{result}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn plan(path: &[[i64; 2]]) -> Vec<u8> {
        serde_json::to_vec(&json!({"skill":"slide.xy.1", "to_mm":path})).unwrap()
    }

    #[test]
    fn whole_segments_include_diagonals_tangencies_and_points() {
        let direct = plan(&[GOAL]);
        let crossing = review(&direct, SCENE, 0);
        assert_eq!(crossing["reason"], "exclusion");
        assert_eq!(crossing["detail"]["segment"], 0);
        assert_eq!(crossing["detail"]["closest_fraction"], json!([5000, 10000]));
        let diagonal = plan(&[[100, 100], GOAL]);
        let diagonal_scene = Scene {
            obstacle_mm: [50, 50],
            ..SCENE
        };
        assert_eq!(review(&diagonal, diagonal_scene, 0)["reason"], "exclusion");
        let tangent = Scene {
            obstacle_mm: [50, 15],
            ..SCENE
        };
        assert_eq!(review(&direct, tangent, 0)["reason"], "exclusion");
        let clear = Scene {
            obstacle_mm: [50, 16],
            ..SCENE
        };
        assert_eq!(review(&direct, clear, 0)["verdict"], "pass");
        assert!(intersection(START, START, [0, 0], 15).is_some());
        assert!(intersection(START, START, [16, 0], 15).is_none());
        let repeated = plan(&[START, GOAL]);
        let at_start = Scene {
            obstacle_mm: START,
            ..SCENE
        };
        assert_eq!(review(&repeated, at_start, 0)["detail"]["segment"], 0);
    }

    #[test]
    fn malformed_plans_and_bounds_are_rejected() {
        for bytes in [
            br#"{"skill":"slide.xy.1","to_mm":[[100,0]],"extra":1}"#.as_slice(),
            br#"{"skill":"slide.xy.1","skill":"slide.xy.1","to_mm":[[100,0]]}"#,
            br#"{"skill":"slide.xy.1","to_mm":[[100.0,0]]}"#,
            br#"{"skill":"slide.xy.1","to_mm":[[1e2,0]]}"#,
            br#"{"skill":"slide.xy.1","to_mm":[[true,0]]}"#,
            br#"{"skill":"slide.xy.1","to_mm":[[100]]}"#,
            br#"{"skill":"slide.xy.1","to_mm":[]}"#,
            br#"{"skill":"other","to_mm":[[100,0]]}"#,
            br#"{"skill":"slide.xy.1","to_mm":[[9223372036854775808,0]]}"#,
        ] {
            assert_eq!(review(bytes, SCENE, 0)["reason"], "invalid_plan");
        }
        for path in [
            vec![[i64::MAX, 0], GOAL],
            vec![[101, 0], GOAL],
            vec![[99, 0]],
        ] {
            assert_eq!(
                review(&plan(&path), SCENE, 0)["reason"],
                "goal_or_workspace"
            );
        }
        assert!(decode(&plan(&vec![GOAL; MAX_POINTS])).is_some());
        assert!(decode(&plan(&vec![GOAL; MAX_POINTS + 1])).is_none());
        assert!(decode(&vec![b' '; MAX_BYTES + 1]).is_none());
    }

    #[test]
    fn time_evidence_changes_and_pass_never_authorize() {
        let detour = plan(&[[0, 20], [100, 20], GOAL]);
        let pass = review(&detour, SCENE, 0);
        assert_eq!(pass["verdict"], "pass");
        assert_eq!(pass["detail"]["end_bound_ms"], 302);
        assert_eq!(review(&detour, SCENE, 97)["verdict"], "pass");
        assert_eq!(review(&detour, SCENE, 98)["reason"], "coverage");
        assert_eq!(review(&detour, SCENE, u64::MAX)["reason"], "coverage");
        for scene in [
            Scene {
                tracking_bound_mm: None,
                ..SCENE
            },
            Scene {
                tracking_bound_mm: Some(6),
                ..SCENE
            },
        ] {
            assert_eq!(review(&detour, scene, 0)["reason"], "tracking_bound");
        }
        let changed = Scene {
            obstacle_mm: [50, 20],
            ..SCENE
        };
        assert_eq!(review(&detour, changed, 0)["reason"], "exclusion");
        let outside = Scene {
            obstacle_mm: [101, 0],
            ..SCENE
        };
        assert_eq!(review(&detour, outside, 0)["reason"], "scene_out_of_scope");
        for report in [
            pass,
            review(&detour, changed, 0),
            review(&detour, SCENE, 98),
        ] {
            assert_eq!(report["permit"], false);
            assert!(report["actual"].is_null());
        }
    }
}
