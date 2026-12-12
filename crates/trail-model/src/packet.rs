use alloc::vec::Vec;

use crate::event::{decode_value, is_revision_id, Event};
use crate::wire::{exact_fields, parse_packet_json, string_field, WireError};

pub const PACKET_FORMAT: &str = "trail-core/packet/1";

/// Validate the outer exchange envelope and independently recompute each event identity.
pub fn decode_packet(input: &[u8]) -> Result<Vec<Event>, WireError> {
    let mut value = parse_packet_json(input)?;
    let format = value
        .get("format")
        .and_then(|v| v.as_str())
        .ok_or(WireError::InvalidPacket)?;
    if format != PACKET_FORMAT {
        return Err(WireError::UnsupportedPacketFormat);
    }
    exact_fields(&value, &["format", "events"]).map_err(|_| WireError::InvalidPacket)?;
    let records = value["events"]
        .as_array_mut()
        .ok_or(WireError::InvalidPacket)?;
    let mut events = Vec::with_capacity(records.len());
    for record in records {
        let fields =
            exact_fields(record, &["revision_id", "body"]).map_err(|_| WireError::InvalidPacket)?;
        let claimed = string_field(fields, "revision_id").map_err(|_| WireError::InvalidPacket)?;
        if !is_revision_id(claimed) {
            return Err(WireError::InvalidPacket);
        }
        let event = decode_value(record["body"].take())?;
        if record["revision_id"] != event.revision_id {
            return Err(WireError::DigestMismatch);
        }
        events.push(event);
    }
    Ok(events)
}
