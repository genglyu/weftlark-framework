//! Storage is a deployment choice. Protocol dimensions come from the two
//! independent tables in a profile. The same gate runs with either layout.
use crate::{Check, Error, Id};
use core::fmt::Debug;

pub trait Item: Copy + Default + Debug + Eq {}
impl<T: Copy + Default + Debug + Eq> Item for T {}

/// Contiguous data. Empty buffers are valid for numeric inputs, not actuator commands.
pub trait Buffer<T: Item>: Default + Clone + Debug + Eq {
    fn as_slice(&self) -> &[T];
    fn collect(values: impl ExactSizeIterator<Item = T>) -> Check<Self>;
    fn from_slice(values: &[T]) -> Check<Self> {
        Self::collect(values.iter().copied())
    }
    fn len(&self) -> usize {
        self.as_slice().len()
    }
    fn is_empty(&self) -> bool {
        self.as_slice().is_empty()
    }
}

pub trait Storage: Copy + Default + Debug + Eq {
    type Array<T: Item>: Buffer<T>;
    type Inputs<T: Item>: Buffer<T>;
    fn unique<T: Item>(values: &[T], name: impl Fn(&T) -> Id) -> bool;
}

/// Allocation-free storage selected at compile time. The default is just a
/// convenience for the small examples. N is the output capacity and M is
/// the independent numeric sensor capacity. Either can exceed the other.
#[derive(Clone, Copy, Default, Debug, PartialEq, Eq)]
pub struct Inline<const N: usize = 32, const M: usize = N>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Axes<T: Item, const N: usize = 32> {
    n: usize,
    data: [T; N],
}

impl<T: Item, const N: usize> Default for Axes<T, N> {
    fn default() -> Self {
        Self {
            n: 0,
            data: [T::default(); N],
        }
    }
}
impl<T: Item, const N: usize> Buffer<T> for Axes<T, N> {
    fn as_slice(&self) -> &[T] {
        &self.data[..self.n]
    }
    fn collect(values: impl ExactSizeIterator<Item = T>) -> Check<Self> {
        let n = values.len();
        if n > N {
            return Err(Error::Capacity);
        }
        let mut out = Self::default();
        for item in values {
            *out.data.get_mut(out.n).ok_or(Error::Capacity)? = item;
            out.n += 1;
        }
        if out.n != n {
            return Err(Error::InvalidEvent);
        }
        Ok(out)
    }
}
impl<T: Item, const N: usize> Axes<T, N> {
    pub fn as_mut_slice(&mut self) -> &mut [T] {
        &mut self.data[..self.n]
    }
}
impl<const N: usize, const M: usize> Storage for Inline<N, M> {
    type Array<T: Item> = Axes<T, N>;
    type Inputs<T: Item> = Axes<T, M>;
    fn unique<T: Item>(values: &[T], name: impl Fn(&T) -> Id) -> bool {
        values
            .iter()
            .enumerate()
            .all(|(i, value)| !values[..i].iter().any(|v| name(v) == name(value)))
    }
}
pub type Values<const N: usize = 32> = Axes<i32, N>;

#[cfg(feature = "alloc")]
mod shared {
    use super::*;
    use alloc::{collections::BTreeSet, sync::Arc, vec::Vec};

    /// Variable dimensions. Immutable slices are shared between proposal,
    /// dispatch, audit and previous-reference state without copying their elements.
    #[derive(Clone, Copy, Default, Debug, Eq, PartialEq)]
    pub struct Dynamic;
    #[derive(Clone, Debug, Eq, PartialEq)]
    pub struct Shared<T: Item>(Arc<[T]>);

    impl<T: Item> Default for Shared<T> {
        fn default() -> Self {
            Self(Arc::default())
        }
    }
    impl<T: Item> From<Vec<T>> for Shared<T> {
        fn from(v: Vec<T>) -> Self {
            Self(v.into())
        }
    }
    impl<T: Item> Buffer<T> for Shared<T> {
        fn as_slice(&self) -> &[T] {
            &self.0
        }
        fn collect(values: impl ExactSizeIterator<Item = T>) -> Check<Self> {
            let n = values.len();
            let mut v = Vec::new();
            v.try_reserve_exact(n).map_err(|_| Error::Capacity)?;
            v.extend(values);
            if n != v.len() {
                return Err(Error::InvalidEvent);
            }
            Ok(v.into())
        }
    }
    impl Storage for Dynamic {
        type Array<T: Item> = Shared<T>;
        type Inputs<T: Item> = Shared<T>;
        fn unique<T: Item>(values: &[T], name: impl Fn(&T) -> Id) -> bool {
            let mut names = BTreeSet::new();
            values.iter().all(|v| names.insert(name(v)))
        }
    }
}
#[cfg(feature = "alloc")]
pub use shared::*;
