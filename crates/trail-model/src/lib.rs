#![no_std]
//! Pure validation and content addressing of Trail event bodies.

extern crate alloc;

mod anchor;
mod event;
mod packet;
mod wire;

pub use anchor::{valid_git_path, validate_anchors};
pub use event::{decode_event, valid_coordinate, Event};
pub use packet::{decode_packet, PACKET_FORMAT};
pub use wire::{is_uuid, parse_json, WireError};
