//! Receiver-local symbol table. Keep this with the installation for its lifetime.
//! A long token is never normalized, truncated or resolved by a hash alone.
use std::{collections::BTreeMap, sync::Arc};
use weftlark::{Check, Error, Id};

#[derive(Default)]
pub struct Names {
    forward: BTreeMap<Arc<str>, Id>,
    reverse: BTreeMap<Id, Arc<str>>,
}

impl Names {
    pub fn intern(&mut self, text: &str) -> Check<Id> {
        match Id::new(text) {
            Err(Error::Capacity) => {}
            other => return other,
        }
        if let Some(key) = self.forward.get(text) {
            return Ok(*key);
        }
        let key = Id::handle(self.forward.len());
        let name: Arc<str> = text.into();
        self.forward.insert(name.clone(), key);
        self.reverse.insert(key, name);
        Ok(key)
    }

    pub fn resolve<'a>(&'a self, key: &'a Id) -> Option<&'a str> {
        if key.as_str().starts_with('@') {
            self.reverse.get(key).map(AsRef::as_ref)
        } else {
            key.valid().then_some(key.as_str())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn long_and_short_names_round_trip_without_aliasing() {
        let mut names = Names::default();
        let prefix = "forward.".repeat(100);
        let a = names.intern(&prefix).unwrap();
        let b = names.intern(&(prefix.clone() + "z")).unwrap();
        assert_ne!(a, b);
        assert_eq!(names.intern(&prefix).unwrap(), a);
        assert_eq!(names.resolve(&a), Some(prefix.as_str()));
        assert_eq!(names.intern(a.as_str()), Err(Error::InvalidEvent));
        assert_eq!(names.resolve(&Id::new("x").unwrap()), Some("x"));
        assert_eq!(names.resolve(&Id::handle(99)), None);
    }
}
