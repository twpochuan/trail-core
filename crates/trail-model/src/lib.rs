#![no_std]
//! Pure validation and content addressing of Trail event bodies.

extern crate alloc;

mod anchor;
mod event;
mod wire;

pub use event::{decode_event, Event};
pub use wire::WireError;
