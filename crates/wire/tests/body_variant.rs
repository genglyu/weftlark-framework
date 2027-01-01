//! Bind the receiver's selected Collective 1 memory to its own body context.
use serde_json::{Value, json};
use weftlark::visibility::body::select;
use weftlark_wire::collective::sharing::load_body;
use weftlark_wire::lock::{hash, hex, manifest_id};

const FAMILY: &[u8] = b"parallel.jaws";
const PROGRAM: &[u8] = b"project moving jaw edges";
const NARROW: &[u8] = b"width=3";
const WIDE: &[u8] = b"width=6";

fn key(bytes: &[u8]) -> String {
    hex(&hash(bytes))
}

fn context(subject: &str) -> Value {
    json!({
        "subject":subject, "world":"simulation", "domain":key(b"bench"),
        "interface":key(b"jaw.edges"), "structure":key(subject.as_bytes()),
        "adapter":key(b"encoder"), "calibration":key(b"fixed.camera"), "members":[]
    })
}

fn origin(subject: &str, parameters: &[u8]) -> Value {
    let mut lock: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/runtime/lock-v1-cases.json"
    ))
    .unwrap();
    let mut learning: Value = serde_json::from_str(include_str!(
        "../../../protocol/profiles/learning/learning-v1-cases.json"
    ))
    .unwrap();
    let ctx = context(subject);
    let unit = json!({
        "collective":"1", "context":hex(&manifest_id(&ctx)), "local":key(parameters),
        "portable":{"body.family":key(FAMILY), "body.project":key(PROGRAM)}
    });
    let mut release = lock["sample"]["release"].take();
    release["artifacts"]["memory"] = json!(hex(&manifest_id(&unit)));
    let mut selection = learning["sample"]["seed"].take();
    for field in ["subject", "world", "domain"] {
        selection[field] = ctx[field].clone();
    }
    selection["release_id"] = json!(hex(&manifest_id(&release)));
    json!({"selection":selection, "release":release, "context":ctx, "unit":unit})
}

#[test]
fn shared_program_selects_the_local_fit_by_context() {
    let configurations = [("narrow", NARROW), ("wide", WIDE)];
    let approved = configurations.map(|(subject, parameters)| {
        let record = origin(subject, parameters);
        let pin = manifest_id(&record["selection"]);
        let variant = load_body(&record, pin, FAMILY, PROGRAM, parameters).unwrap();
        assert_eq!(variant.selection, pin);
        variant
    });
    for (subject, parameters) in configurations {
        let observed = manifest_id(&context(subject));
        let selected = select(&approved, hash(FAMILY), observed).unwrap();
        assert_eq!(selected.program, hash(PROGRAM));
        assert_eq!(selected.parameters, hash(parameters));
    }
}

#[test]
fn a_pinned_selection_rejects_substituted_bytes_or_memory() {
    let mut record = origin("narrow", NARROW);
    let pin = manifest_id(&record["selection"]);
    assert!(load_body(&record, pin, b"other", PROGRAM, NARROW).is_err());
    assert!(load_body(&record, pin, FAMILY, b"other", NARROW).is_err());
    assert!(load_body(&record, pin, FAMILY, PROGRAM, WIDE).is_err());
    assert!(load_body(&origin("wide", WIDE), pin, FAMILY, PROGRAM, WIDE).is_err());

    record["unit"]["local"] = json!(key(WIDE));
    assert!(load_body(&record, pin, FAMILY, PROGRAM, WIDE).is_err());
    record["release"]["artifacts"]["memory"] = json!(hex(&manifest_id(&record["unit"])));
    assert!(load_body(&record, pin, FAMILY, PROGRAM, WIDE).is_err());
}
