use alloc::{collections::BTreeSet, format, string::String, vec::Vec};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

use crate::anchor::validate_anchors;
use crate::wire::WireError::InvalidEvent;
use crate::wire::{exact_fields, is_uuid, lower_hex, parse_json, string_field, WireError};

/// Permanent object key and the exact revision it names.
#[derive(Debug, PartialEq, Eq, PartialOrd, Ord, serde::Serialize)]
pub struct Coordinate {
    pub origin_store_id: String,
    pub object_ulid: String,
    pub revision_id: String,
}

impl TryFrom<&Value> for Coordinate {
    type Error = WireError;

    fn try_from(value: &Value) -> Result<Self, WireError> {
        let (origin, object, revision) = coordinate(value)?;
        Ok(Self {
            origin_store_id: origin.into(),
            object_ulid: object.into(),
            revision_id: revision.into(),
        })
    }
}

#[derive(Debug, PartialEq, Eq)]
pub struct Edge {
    pub verb: String,
    pub to: Coordinate,
}

/// Validated snapshot and the identity computed from its canonical bytes.
#[derive(Debug, PartialEq, Eq)]
pub struct Event {
    pub origin_store_id: String,
    pub object_ulid: String,
    pub revision_id: String,
    pub parents: Vec<String>,
    pub kind: String,
    pub canonical: Vec<u8>,
    pub edges: Vec<Edge>,
    pub annotations: Map<String, Value>,
}

/// Decode a complete M1 Draft 2 event body and compute its SHA-256 revision ID.
pub fn decode_event(input: &[u8]) -> Result<Event, WireError> {
    decode_value(parse_json(input)?)
}

/// Construct an event from native values. Use decode_event for wire bytes.
pub fn build_event(mut value: Value) -> Result<Event, WireError> {
    crate::wire::prepare(&mut value, 0)?;
    decode_value(value)
}

pub(super) fn decode_value(mut value: Value) -> Result<Event, WireError> {
    let fields = value.as_object().ok_or(InvalidEvent)?;
    if string_field(fields, "format")? != "trail-core/event/2-draft" {
        return Err(WireError::UnsupportedEventFormat);
    }
    let fields = exact_fields(
        &value,
        &[
            "format",
            "object",
            "origin",
            "kind",
            "parents",
            "text",
            "edges",
            "annotations",
        ],
    )?;
    let key = exact_fields(&fields["object"], &["origin_store_id", "object_ulid"])?;
    let (store_id, ulid) = object_key(key)?;
    let origin = exact_fields(&fields["origin"], &["type", "actor_id"])?;
    if !matches!(string_field(origin, "type")?, "human" | "agent")
        || string_field(origin, "actor_id")?.is_empty()
    {
        return Err(InvalidEvent);
    }
    let kind = string_field(fields, "kind")?;
    if !namespaced(kind) {
        return Err(InvalidEvent);
    }
    string_field(fields, "text")?;
    let parents = parent_ids(&fields["parents"])?;
    let edges = decode_edges(&fields["edges"])?;
    validate_annotations(&fields["annotations"])?;

    let canonical = serde_json::to_vec(&value).map_err(|_| InvalidEvent)?;
    Ok(Event {
        origin_store_id: store_id.into(),
        object_ulid: ulid.into(),
        revision_id: format!("sha256:{:x}", Sha256::digest(&canonical)),
        parents,
        kind: kind.into(),
        canonical,
        edges,
        annotations: match value["annotations"].take() {
            Value::Object(map) => map,
            _ => return Err(InvalidEvent),
        },
    })
}

fn object_key(fields: &Map<String, Value>) -> Result<(&str, &str), WireError> {
    let store_id = string_field(fields, "origin_store_id")?;
    let ulid = string_field(fields, "object_ulid")?;
    if !is_uuid(store_id)
        || ulid.len() != 26
        || !matches!(ulid.as_bytes()[0], b'0'..=b'7')
        || !ulid.bytes().all(|b| {
            matches!(b, b'0'..=b'9' | b'A'..=b'H' | b'J' | b'K'
                                            | b'M' | b'N' | b'P'..=b'T' | b'V'..=b'Z')
        })
    {
        return Err(InvalidEvent);
    }
    Ok((store_id, ulid))
}

pub(super) fn is_revision_id(s: &str) -> bool {
    s.strip_prefix("sha256:")
        .is_some_and(|hex| hex.len() == 64 && hex.bytes().all(lower_hex))
}

/// Whether the value contains exactly one valid permanent object key.
pub fn valid_object_key(value: &Value) -> bool {
    value
        .as_object()
        .is_some_and(|obj| obj.len() == 2 && object_key(obj).is_ok())
}

/// Whether a name has the syntax required for event kinds and annotations.
pub fn namespaced(s: &str) -> bool {
    fn component(part: &str) -> bool {
        let mut bytes = part.bytes();
        bytes.next().is_some_and(|b| b.is_ascii_lowercase())
            && bytes
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'_' | b'-'))
    }
    s.split_once('/')
        .is_some_and(|(ns, name)| component(ns) && component(name))
}

fn parent_ids(value: &Value) -> Result<Vec<String>, WireError> {
    let array = value.as_array().ok_or(InvalidEvent)?;
    let mut parents: Vec<String> = Vec::with_capacity(array.len());
    for item in array {
        let id = item
            .as_str()
            .filter(|s| is_revision_id(s))
            .ok_or(InvalidEvent)?;
        if parents.last().is_some_and(|last| last.as_str() >= id) {
            return Err(InvalidEvent);
        }
        parents.push(id.into());
    }
    Ok(parents)
}

fn coordinate(value: &Value) -> Result<(&str, &str, &str), WireError> {
    let fields = exact_fields(value, &["origin_store_id", "object_ulid", "revision_id"])?;
    let (origin, object) = object_key(fields)?;
    let revision = string_field(fields, "revision_id")?;
    if !is_revision_id(revision) {
        return Err(InvalidEvent);
    }
    Ok((origin, object, revision))
}

/// Whether a decoded value is precisely a permanent object key and a pinned revision.
pub fn valid_coordinate(value: &Value) -> bool {
    coordinate(value).is_ok()
}

fn decode_edges(value: &Value) -> Result<Vec<Edge>, WireError> {
    let mut edges = Vec::new();
    let mut seen = BTreeSet::new();
    for edge in value.as_array().ok_or(InvalidEvent)? {
        let fields = exact_fields(edge, &["verb", "to"])?;
        let verb = string_field(fields, "verb")?;
        if !matches!(verb, "cites" | "verifies" | "contradicts") {
            return Err(InvalidEvent);
        }
        let (store_id, ulid, revision) = coordinate(&fields["to"])?;
        if !seen.insert((verb, store_id, ulid, revision)) {
            return Err(InvalidEvent);
        }
        edges.push(Edge {
            verb: verb.into(),
            to: Coordinate {
                origin_store_id: store_id.into(),
                object_ulid: ulid.into(),
                revision_id: revision.into(),
            },
        });
    }
    Ok(edges)
}

fn validate_annotations(value: &Value) -> Result<(), WireError> {
    for (name, value) in value.as_object().ok_or(InvalidEvent)? {
        if !namespaced(name) {
            return Err(InvalidEvent);
        }
        match name.as_str() {
            "brief/alias" if !value.is_string() => return Err(InvalidEvent),
            "core/anchors" => validate_anchors(value)?,
            _ => {}
        }
    }
    Ok(())
}
