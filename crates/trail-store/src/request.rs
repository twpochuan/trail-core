use crate::error::StoreError;
use serde_json::{Map, Value};
use trail_model::{parse_json, WireError};

pub(crate) fn invalid() -> StoreError {
    StoreError::new("invalid_request", "Invalid control request")
}

pub(crate) fn request(input: &[u8], op: &str, fields: &[&str]) -> Result<Value, StoreError> {
    let value = parse_json(input).map_err(|e| match e {
        WireError::ResourceLimit => StoreError::new("resource_limit", e.to_string()),
        _ => invalid(),
    })?;
    let body = value.as_object().ok_or_else(invalid)?;
    if body.len() != fields.len()
        || !fields.iter().all(|key| body.contains_key(*key))
        || body["op"].as_str() != Some(op)
    {
        return Err(invalid());
    }
    Ok(value)
}

pub(crate) fn nonempty<'a>(
    body: &'a Map<String, Value>,
    name: &str,
) -> Result<&'a str, StoreError> {
    body.get(name)
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())
        .ok_or_else(invalid)
}
