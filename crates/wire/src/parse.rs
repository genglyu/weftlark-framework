//! Reject duplicate JSON members at every nesting level. Keep decimal and
//! exponent forms out of the integer-only profile, including the -0 edge.
use serde::de::{self, Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use serde_json::{Map, Value};
use std::fmt;
use weftlark::{Grade, Id, MAX_TIME};

pub(crate) fn token(v: &Value) -> bool {
    v.as_str().is_some_and(Id::is_token)
}
/// Read a canonical nanosecond string in the protocol time range.
pub fn time(v: &Value) -> Option<u64> {
    let s = v.as_str()?;
    if (s.len() > 1 && s.starts_with('0')) || !s.bytes().all(|c| c.is_ascii_digit()) {
        return None;
    }
    s.parse().ok().filter(|&t| t <= MAX_TIME)
}

pub(crate) fn grade(v: &Value) -> Option<Grade> {
    match v.as_str()? {
        "pass" => Some(Grade::Pass),
        "fail" => Some(Grade::Fail),
        "unknown" => Some(Grade::Unknown),
        _ => None,
    }
}

pub(crate) fn grade_name(g: Grade) -> &'static str {
    match g {
        Grade::Pass => "pass",
        Grade::Fail => "fail",
        Grade::Unknown => "unknown",
    }
}

pub(crate) fn positive(v: &Value) -> bool {
    v.as_u64().is_some_and(|n| n > 0 && n <= u32::MAX as u64)
}

struct Unique(Value);
impl<'de> Deserialize<'de> for Unique {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct Read;
        impl<'de> Visitor<'de> for Read {
            type Value = Unique;
            fn expecting(&self, w: &mut fmt::Formatter<'_>) -> fmt::Result {
                w.write_str("JSON value without duplicate keys")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut a: A) -> Result<Unique, A::Error> {
                let mut obj = Map::new();
                while let Some((k, Unique(v))) = a.next_entry::<String, Unique>()? {
                    if obj.insert(k, v).is_some() {
                        return Err(de::Error::custom("duplicate field"));
                    }
                }
                Ok(Unique(Value::Object(obj)))
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut a: A) -> Result<Unique, A::Error> {
                let mut arr = Vec::new();
                while let Some(Unique(v)) = a.next_element::<Unique>()? {
                    arr.push(v)
                }
                Ok(Unique(Value::Array(arr)))
            }
            fn visit_i64<E>(self, v: i64) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_u64<E>(self, v: u64) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_f64<E>(self, v: f64) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_bool<E>(self, v: bool) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_str<E>(self, v: &str) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_unit<E>(self) -> Result<Unique, E> {
                Ok(Unique(Value::Null))
            }
        }
        d.deserialize_any(Read)
    }
}
pub fn parse(bytes: &mut [u8]) -> Option<Value> {
    let mut quoted = false;
    let mut escaped = false;
    for i in 0..bytes.len() {
        let c = bytes[i];
        if quoted {
            if escaped {
                escaped = false;
            } else if c == b'\\' {
                escaped = true;
            } else if c == b'"' {
                quoted = false;
            }
        } else if c == b'"' {
            quoted = true;
        } else if c == b'-'
            && bytes.get(i + 1) == Some(&b'0')
            && (i == 0 || b" \t\n\r:,[{".contains(&bytes[i - 1]))
            && bytes.get(i + 2).is_none_or(|v| b",]} \t\n\r".contains(v))
        {
            bytes[i] = b' ';
        }
    }
    serde_json::from_slice::<Unique>(bytes).ok().map(|e| e.0)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn zero_and_keys() {
        let v = parse(&mut br#"{"a":[-0,"x-0",-0.0,0e0]}"#.to_vec()).unwrap();
        assert_eq!(v["a"][0].as_i64(), Some(0));
        assert_eq!(v["a"][1], "x-0");
        assert_eq!(v["a"][2].as_i64(), None);
        assert_eq!(v["a"][3].as_i64(), None);
        assert!(parse(&mut br#"{"a":{"b":1,"\u0062":2}}"#.to_vec()).is_none());
    }
}
