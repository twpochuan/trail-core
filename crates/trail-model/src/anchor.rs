use alloc::string::String;
use serde_json::{Map, Value};

use crate::wire::WireError::InvalidEvent;
use crate::wire::{exact_fields, is_uuid, lower_hex, string_field, WireError};

pub(super) fn validate_anchors(value: &Value) -> Result<(), WireError> {
    for anchor in value.as_array().ok_or(InvalidEvent)? {
        let fields = anchor.as_object().ok_or(InvalidEvent)?;
        let target = fields.get("target").ok_or(InvalidEvent)?;
        let target_fields = target.as_object().ok_or(InvalidEvent)?;
        let at = fields
            .get("at")
            .and_then(Value::as_object)
            .ok_or(InvalidEvent)?;
        match string_field(target_fields, "scheme")? {
            "" => return Err(InvalidEvent),
            "git-path" => validate_git(target, at)?,
            _ => {}
        }
    }
    Ok(())
}

fn validate_git(target: &Value, at: &Map<String, Value>) -> Result<(), WireError> {
    let target = exact_fields(target, &["scheme", "repo", "path"])?;
    let path = string_field(target, "path")?;
    if !is_uuid(string_field(target, "repo")?)
        || path.contains('\0')
        || path.split('/').any(|part| matches!(part, "" | "." | ".."))
    {
        return Err(InvalidEvent);
    }
    let oid_len = match string_field(at, "object_format")? {
        "sha1" => 40,
        "sha256" => 64,
        _ => return Err(InvalidEvent),
    };
    for key in ["commit", "blob"] {
        let oid = string_field(at, key)?;
        if oid.len() != oid_len || !oid.bytes().all(lower_hex) {
            return Err(InvalidEvent);
        }
    }
    if let Some(lines) = at.get("lines") {
        let [first, last] = lines.as_array().ok_or(InvalidEvent)?.as_slice() else {
            return Err(InvalidEvent);
        };
        let first = first.as_u64().ok_or(InvalidEvent)?;
        let last = last.as_u64().ok_or(InvalidEvent)?;
        if first == 0 || first > last {
            return Err(InvalidEvent);
        }
    }
    if at.len() != 3 + usize::from(at.contains_key("lines")) {
        return Err(InvalidEvent);
    }
    Ok(())
}
