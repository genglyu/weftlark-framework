//! One trusted publication, two delivery paths and two possible recipient histories.
//! Synthetic data only. This example neither runs the advice nor promotes a release.
#![forbid(unsafe_code)]
use serde_json::{Value, json};
use std::collections::BTreeMap;
use weftlark_wire::collective::sharing::{Catalog, Route};
use weftlark_wire::lock::{hash, hex, manifest_id};
use weftlark_wire::parse;

const GATE: &[u8] = br#"{"station_offset_mm":30}"#;
const RECHECK: &[u8] = br#"{"when":"occluded","seek":"side.view"}"#;

fn key(data: &[u8]) -> String {
    hex(&hash(data))
}

fn context(subject: &str) -> Value {
    json!({
        "subject":subject, "world":"simulation", "domain":key(b"dock"),
        "interface":key(b"relative.dock.1"), "structure":key(b"cart.1"),
        "adapter":key(format!("{subject}.adapter").as_bytes()),
        "calibration":key(format!("{subject}.zero").as_bytes()), "members":[]
    })
}

fn unit(ctx: &Value, shared: Value, fit: &[u8]) -> Value {
    json!({
        "collective":"1", "context":hex(&manifest_id(ctx)),
        "portable":shared, "local":key(fit)
    })
}

fn publication() -> Value {
    // Build the synthetic sender's original record from the protocol fixtures.
    let lock: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/runtime/lock-v1-cases.json"
    ))
    .unwrap();
    let learning: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/learning/learning-v1-cases.json"
    ))
    .unwrap();
    let ctx = context("A");
    let shared = json!({"gate":key(GATE), "recheck":key(RECHECK)});
    let memory = unit(&ctx, shared, b"A.zero=4");
    let mut release = lock["sample"]["release"].clone();
    release["artifacts"]["memory"] = json!(hex(&manifest_id(&memory)));
    let mut selection = learning["sample"]["seed"].clone();
    for k in ["subject", "world", "domain"] {
        selection[k] = ctx[k].clone();
    }
    selection["release_id"] = json!(hex(&manifest_id(&release)));
    json!({"selection":selection, "release":release, "context":ctx, "unit":memory})
}

fn main() -> Result<(), &'static str> {
    let original = publication();
    // Stand in for the independent approval of A's original before distribution.
    // Never derive the trusted pin from a received copy in a live application.
    let pin = manifest_id(&original);
    let mut relay_bytes = original.to_string().into_bytes();
    let relayed = parse::parse(&mut relay_bytes).ok_or("bad_relay")?;
    let cache = BTreeMap::from([(key(RECHECK), RECHECK)]);
    let remote = BTreeMap::from([(key(GATE), GATE)]);
    let target = context("B");

    for (base, expected) in [
        (json!({"recheck":key(RECHECK)}), Route::Transfer),
        (
            json!({"recheck":key(RECHECK),"bay":key(b"bay.rule")}),
            Route::Merge,
        ),
    ] {
        let local = unit(&target, base, b"B.zero=-7");
        let mut catalog = Catalog::new(&target, &local, "memory")?;
        catalog.offer(&original, pin)?;
        catalog.offer(&relayed, pin)?;

        let mut hits = catalog.lookup("gate");
        let offer = hits.next().ok_or("missing_origin")?;
        assert!(hits.next().is_none());
        assert_eq!(offer.route(), expected);
        let mut requests = 0;
        let bodies = offer.fetch(|digest| {
            cache
                .get(digest)
                .or_else(|| {
                    requests += 1;
                    remote.get(digest)
                })
                .map(|body| body.to_vec())
        })?;
        assert_eq!(requests, 1);
        assert_eq!(bodies.len(), 2);
        println!(
            "A -> B: {:?}, 2 deliveries, 1 origin, 2 verified objects, 1 cache miss",
            offer.route()
        );
    }
    Ok(())
}
