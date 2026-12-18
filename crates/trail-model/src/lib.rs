#![forbid(unsafe_code)]
#![no_std]
//! Pure validation and content addressing of Trail event bodies.

extern crate alloc;

mod anchor;
mod event;
mod packet;
mod wire;

pub use anchor::{valid_git_path, validate_anchors, GitAnchor, GitPin, GitTarget};
pub use event::{
    build_event, decode_event, namespaced, valid_coordinate, valid_object_key, Coordinate, Edge,
    Event,
};
pub use packet::{decode_packet, PACKET_FORMAT};
pub use wire::{is_uuid, parse_json, WireError};
