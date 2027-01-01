//! Lock 1 checks. The caller supplies a trusted pin and digests from the
//! installed bytes. Comparing two untrusted manifests cannot authorize a run.
use crate::decode::{Packet, decode};
use serde_json::Value;
use sha2::{Digest as _, Sha256};
use weftlark::{Digest, Installation, LOCK_VERSION, PROTOCOL_VERSION, SCOPE_VERSION, Scope, World};

#[derive(Debug, Copy, Clone, PartialEq, Eq)]
pub enum Failure {
    InvalidLock,
    UnsupportedLock,
    IncompatibleProfile,
    WrongRelease,
    WrongBinding,
    ArtifactMismatch,
}
use Failure::*;

impl Failure {
    pub fn as_str(self) -> &'static str {
        match self {
            InvalidLock => "invalid_lock",
            UnsupportedLock => "unsupported_lock",
            IncompatibleProfile => "incompatible_profile",
            WrongRelease => "wrong_release",
            WrongBinding => "wrong_binding",
            ArtifactMismatch => "artifact_mismatch",
        }
    }
}
impl std::fmt::Display for Failure {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}
impl std::error::Error for Failure {}

pub(crate) const BEHAVIOR: &[&str] = &[
    "skill", "monitor", "verifier", "planner", "arbiter", "model", "memory",
];
const OPTIONAL: &[&str] = &["planner", "arbiter", "model", "memory"];
const ENVIRONMENT: &[&str] = &[
    "runtime",
    "adapter",
    "transport",
    "plant",
    "calibration",
    "scenario",
];

pub(crate) fn fields(v: &Value, keys: &[&str]) -> bool {
    v.as_object()
        .is_some_and(|m| m.len() == keys.len() && keys.iter().all(|k| m.contains_key(*k)))
}
pub(crate) fn digest(value: &Value) -> bool {
    value.as_str().is_some_and(is_digest)
}
pub(crate) fn is_digest(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}
pub(crate) fn inventory(v: &Value, keys: &[&str]) -> bool {
    fields(v, keys)
        && keys
            .iter()
            .all(|k| digest(&v[*k]) || (OPTIONAL.contains(k) && v[*k].is_null()))
}

/// Hash original bytes, without normalization, for one installed artifact.
pub fn hash(bytes: &[u8]) -> Digest {
    Sha256::digest(bytes).into()
}

pub fn hex(id: &Digest) -> String {
    use std::fmt::Write;
    let mut s = String::with_capacity(64);
    for byte in id {
        write!(s, "{byte:02x}").expect("infallible string write");
    }
    s
}

/// Hash a validated record with Lock 1's restricted ASCII vocabulary.
pub fn manifest_id(manifest: &Value) -> Digest {
    let mut sorted = manifest.clone();
    sorted.sort_all_objects();
    hash(sorted.to_string().as_bytes())
}

/// Project the invariant properties of a valid configure record into a behavior contract.
pub fn contract(configure: &Value) -> Result<Value, Failure> {
    let mut out = configure.clone();
    let m = out.as_object_mut().ok_or(IncompatibleProfile)?;
    for key in ["v", "op", "resource", "clock", "context", "epoch", "floor"] {
        m.remove(key);
    }
    for axis in out["axes"].as_array_mut().ok_or(IncompatibleProfile)? {
        axis.as_object_mut()
            .ok_or(IncompatibleProfile)?
            .remove("initial");
    }
    Ok(out)
}

/// Can this static contract be projected from any valid base profile?
/// Only the fields omitted by `contract` are free. Use the lower limit as a
/// witness for each initial value and discard the whole profile immediately.
/// This yields no binding, observation, equipment identity or installation.
pub(crate) fn valid_contract(spec: &Value) -> bool {
    let mut example = spec.clone();
    let Some(fields) = example.as_object_mut() else {
        return false;
    };
    let Some(axes) = fields.get_mut("axes").and_then(Value::as_array_mut) else {
        return false;
    };
    for axis in axes {
        let Some(fields) = axis.as_object_mut() else {
            return false;
        };
        let Some(min) = fields.get("min").cloned() else {
            return false;
        };
        if fields.insert("initial".into(), min).is_some() {
            return false;
        }
    }
    for (key, value) in [
        ("v", Value::from(PROTOCOL_VERSION)),
        ("op", Value::from("configure")),
        ("resource", Value::from("resource")),
        ("clock", Value::from("clock")),
        ("context", Value::from("context")),
        ("epoch", Value::from(1)),
        ("floor", Value::from(0)),
    ] {
        if fields.insert(key.into(), value).is_some() {
            return false;
        }
    }
    matches!(decode(&example, &mut crate::Names::default()), Ok(Packet::Configure(p)) if p.valid())
}

/// Check the offline test record. A live loader must instead supply the trusted
/// pin and independently measured inventory to [`verify`].
pub fn preflight(
    v: &Value,
    names: &mut crate::Names,
) -> Result<Installation<weftlark::Dynamic>, Failure> {
    if !fields(v, &["release", "binding", "pin", "installed"]) {
        return Err(InvalidLock);
    }
    verify(
        &v["release"],
        &v["binding"],
        v["pin"].as_str().ok_or(InvalidLock)?,
        &v["installed"],
        names,
    )
}

/// Validate a pinned pair and return the only profile that can be opened under this binding.
pub fn verify(
    release: &Value,
    binding: &Value,
    pin: &str,
    installed: &Value,
    names: &mut crate::Names,
) -> Result<Installation<weftlark::Dynamic>, Failure> {
    let config = &binding["configure"];
    let behavior = &release["artifacts"];
    let environment = &binding["artifacts"];
    if !fields(
        release,
        &["lock", "base", "scope", "parent", "contract", "artifacts"],
    ) || !fields(
        binding,
        &[
            "lock",
            "release_id",
            "world",
            "run",
            "configure",
            "artifacts",
        ],
    ) || ![
        &release["lock"],
        &release["base"],
        &release["scope"],
        &binding["lock"],
    ]
    .iter()
    .all(|v| v.is_string())
        || !(release["parent"].is_null() || digest(&release["parent"]))
        || !digest(&binding["release_id"])
        || !digest(&Value::from(pin))
        || !config.is_object()
        || !release["contract"].is_object()
        || !inventory(behavior, BEHAVIOR)
        || !inventory(environment, ENVIRONMENT)
        || !inventory(installed, &[BEHAVIOR, ENVIRONMENT].concat())
    {
        return Err(InvalidLock);
    }
    let world = match binding["world"].as_str() {
        Some("physical") => World::Physical,
        Some("simulation") => World::Simulation,
        _ => return Err(InvalidLock),
    };
    let run = names
        .intern(binding["run"].as_str().ok_or(InvalidLock)?)
        .map_err(|_| InvalidLock)?;
    if release["lock"] != LOCK_VERSION
        || binding["lock"] != LOCK_VERSION
        || release["base"] != PROTOCOL_VERSION
        || release["scope"] != SCOPE_VERSION
    {
        return Err(UnsupportedLock);
    }
    let Ok(Packet::Configure(profile)) = decode(config, names) else {
        return Err(IncompatibleProfile);
    };
    if !profile.valid() || contract(config)? != release["contract"] {
        return Err(IncompatibleProfile);
    }
    let release_id = manifest_id(release);
    if hex(&release_id) != binding["release_id"] {
        return Err(WrongRelease);
    }
    let binding_id = manifest_id(binding);
    if hex(&binding_id) != pin {
        return Err(WrongBinding);
    }
    if BEHAVIOR.iter().any(|k| behavior[*k] != installed[*k])
        || ENVIRONMENT.iter().any(|k| environment[*k] != installed[*k])
    {
        return Err(ArtifactMismatch);
    }
    Ok(Installation {
        release_id,
        binding_id,
        scope: Scope::new(world, run).map_err(|_| InvalidLock)?,
        profile: *profile,
    })
}
