use alloc::{string::String, vec::Vec};
use core::{fmt, str};
use serde::de::DeserializeOwned;
use serde_json::{Deserializer, Map, Value};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WireError {
    InvalidEvent,
    UnsupportedEventFormat,
    InvalidPacket,
    UnsupportedPacketFormat,
    DigestMismatch,
    ResourceLimit,
}

impl WireError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::InvalidEvent => "invalid_event",
            Self::UnsupportedEventFormat => "unsupported_event_format",
            Self::InvalidPacket => "invalid_packet",
            Self::UnsupportedPacketFormat => "unsupported_packet_format",
            Self::DigestMismatch => "digest_mismatch",
            Self::ResourceLimit => "resource_limit",
        }
    }
}

impl fmt::Display for WireError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.code())
    }
}

impl core::error::Error for WireError {}

const MAX_SAFE_INTEGER: i64 = 9_007_199_254_740_991;
// Bound recursive parsing, serialization, and destruction of the decoded tree.
const MAX_CONTAINERS: usize = 64;

/// Parse the lexical JSON profile shared by events and control requests.
pub fn parse_json(input: &[u8]) -> Result<Value, WireError> {
    parse_bounded(input, MAX_CONTAINERS)
}

pub(super) fn parse_packet_json(input: &[u8]) -> Result<Value, WireError> {
    // Packet object, records array, and record object wrap the unchanged event body.
    parse_bounded(input, MAX_CONTAINERS + 3).map_err(|error| match error {
        WireError::InvalidEvent => WireError::InvalidPacket,
        other => other,
    })
}

fn valid_key(name: &str) -> bool {
    !name.is_empty() && name.bytes().all(|b| b.is_ascii_graphic())
}

/// Apply the wire profile to programmatically constructed JSON before hashing.
/// Untrusted bytes must go through the lexical parser to catch duplicates and spelling.
pub(super) fn prepare(value: &mut Value, depth: usize) -> Result<(), WireError> {
    match value {
        Value::Array(_) | Value::Object(_) if depth >= MAX_CONTAINERS => {
            return Err(WireError::ResourceLimit)
        }
        Value::Object(fields) => {
            for (name, child) in fields.iter_mut() {
                if !valid_key(name) {
                    return Err(WireError::InvalidEvent);
                }
                prepare(child, depth + 1)?;
            }
            fields.sort_keys();
        }
        Value::Array(items) => {
            for child in items {
                prepare(child, depth + 1)?;
            }
        }
        Value::Number(number) => {
            let n = number
                .as_i64()
                .filter(|n| (-MAX_SAFE_INTEGER..=MAX_SAFE_INTEGER).contains(n))
                .ok_or(WireError::InvalidEvent)?;
            *number = n.into();
        }
        _ => {}
    }
    Ok(())
}

fn parse_bounded(input: &[u8], max_depth: usize) -> Result<Value, WireError> {
    let mut parser = Parser {
        rest: input,
        max_depth,
    };
    let value = parser.value(0)?;
    parser.whitespace();
    if !parser.rest.is_empty() {
        return Err(WireError::InvalidEvent);
    }
    Ok(value)
}

struct Parser<'a> {
    rest: &'a [u8],
    max_depth: usize,
}

fn is_whitespace(byte: u8) -> bool {
    matches!(byte, b' ' | b'\n' | b'\r' | b'\t')
}

impl Parser<'_> {
    fn whitespace(&mut self) {
        let end = self.rest.iter().take_while(|&&b| is_whitespace(b)).count();
        self.rest = &self.rest[end..];
    }

    fn consume(&mut self, byte: u8) -> bool {
        if let Some(tail) = self.rest.strip_prefix(&[byte]) {
            self.rest = tail;
            true
        } else {
            false
        }
    }

    fn value(&mut self, depth: usize) -> Result<Value, WireError> {
        self.whitespace();
        match self.rest.first() {
            Some(b'{' | b'[') if depth >= self.max_depth => Err(WireError::ResourceLimit),
            Some(b'{') => self.object(depth + 1),
            Some(b'[') => self.array(depth + 1),
            Some(b'"') => self.scalar().map(Value::String),
            Some(b't' | b'f') => self.scalar().map(Value::Bool),
            Some(b'n') => self.scalar::<()>().map(|()| Value::Null),
            Some(b'-' | b'0'..=b'9') => self.integer(),
            _ => Err(WireError::InvalidEvent),
        }
    }

    // Read one token. serde_json's string decoder checks UTF-8 and surrogate pairs.
    fn scalar<T: DeserializeOwned>(&mut self) -> Result<T, WireError> {
        let mut tokens = Deserializer::from_slice(self.rest).into_iter::<T>();
        let value = tokens
            .next()
            .ok_or(WireError::InvalidEvent)?
            .map_err(|_| WireError::InvalidEvent)?;
        self.rest = &self.rest[tokens.byte_offset()..];
        Ok(value)
    }

    fn integer(&mut self) -> Result<Value, WireError> {
        let end = self
            .rest
            .iter()
            .position(|&b| is_whitespace(b) || matches!(b, b',' | b'}' | b']'))
            .unwrap_or(self.rest.len());
        let (token, tail) = self.rest.split_at(end);
        let digits = token.strip_prefix(b"-").unwrap_or(token);
        if token != b"0"
            && (!matches!(digits.first(), Some(b'1'..=b'9'))
                || !digits.iter().all(u8::is_ascii_digit))
        {
            return Err(WireError::InvalidEvent);
        }
        let number: i64 = str::from_utf8(token)
            .ok()
            .and_then(|s| s.parse().ok())
            .filter(|n| (-MAX_SAFE_INTEGER..=MAX_SAFE_INTEGER).contains(n))
            .ok_or(WireError::InvalidEvent)?;
        self.rest = tail;
        Ok(Value::from(number))
    }

    fn array(&mut self, depth: usize) -> Result<Value, WireError> {
        self.rest = &self.rest[1..];
        self.whitespace();
        let mut values = Vec::new();
        if !self.consume(b']') {
            loop {
                values.push(self.value(depth)?);
                self.whitespace();
                if self.consume(b']') {
                    break;
                }
                if !self.consume(b',') {
                    return Err(WireError::InvalidEvent);
                }
            }
        }
        Ok(Value::Array(values))
    }

    fn object(&mut self, depth: usize) -> Result<Value, WireError> {
        self.rest = &self.rest[1..];
        self.whitespace();
        let mut fields = Map::new();
        if !self.consume(b'}') {
            loop {
                self.whitespace();
                if self.rest.first() != Some(&b'"') {
                    return Err(WireError::InvalidEvent);
                }
                let name = self.scalar::<String>()?;
                if !valid_key(&name) || fields.contains_key(&name) {
                    return Err(WireError::InvalidEvent);
                }
                self.whitespace();
                if !self.consume(b':') {
                    return Err(WireError::InvalidEvent);
                }
                fields.insert(name, self.value(depth)?);
                self.whitespace();
                if self.consume(b'}') {
                    break;
                }
                if !self.consume(b',') {
                    return Err(WireError::InvalidEvent);
                }
            }
        }
        // For visible ASCII, byte order equals RFC 8785's UTF-16 code unit order.
        fields.sort_keys();
        Ok(Value::Object(fields))
    }
}

pub(super) fn exact_fields<'a>(
    value: &'a Value,
    required: &[&str],
) -> Result<&'a Map<String, Value>, WireError> {
    value
        .as_object()
        .filter(|map| map.len() == required.len() && required.iter().all(|k| map.contains_key(*k)))
        .ok_or(WireError::InvalidEvent)
}

pub(super) fn string_field<'a>(
    fields: &'a Map<String, Value>,
    key: &str,
) -> Result<&'a str, WireError> {
    fields
        .get(key)
        .and_then(Value::as_str)
        .ok_or(WireError::InvalidEvent)
}

pub(super) fn lower_hex(byte: u8) -> bool {
    byte.is_ascii_digit() || matches!(byte, b'a'..=b'f')
}

pub fn is_uuid(s: &str) -> bool {
    s.len() == 36
        && s.bytes().enumerate().all(|(i, b)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                b == b'-'
            } else {
                lower_hex(b)
            }
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    use alloc::format;

    #[test]
    fn nesting_limit_is_an_operational_result() {
        let nested = |n| format!("{}0{}", "[".repeat(n), "]".repeat(n));
        assert!(parse_json(nested(MAX_CONTAINERS).as_bytes()).is_ok());
        assert_eq!(
            parse_json(nested(MAX_CONTAINERS + 1).as_bytes()),
            Err(WireError::ResourceLimit)
        );
    }

    #[test]
    fn native_and_wire_values_share_profile_limits() {
        let mut nested = Value::Null;
        for _ in 0..MAX_CONTAINERS {
            nested = Value::Array(alloc::vec![nested]);
        }
        for mut value in [
            serde_json::json!({"z": MAX_SAFE_INTEGER, "a": -MAX_SAFE_INTEGER}),
            serde_json::json!({"bad key": 1}),
            Value::from(MAX_SAFE_INTEGER + 1),
            nested.clone(),
            Value::Array(alloc::vec![nested]),
        ] {
            let parsed = parse_json(&serde_json::to_vec(&value).unwrap());
            assert_eq!(prepare(&mut value, 0).map(|_| value), parsed);
        }
    }

    #[test]
    fn canonical_escaping_and_order_use_decoded_characters() {
        let value =
            parse_json(br#"{"a":"\u007f\u2028\/","\u0022":"\u0000\u000b\b\t\n\f\r"}"#).unwrap();
        let canonical = serde_json::to_string(&value).unwrap();
        assert_eq!(
            canonical,
            "{\"\\\"\":\"\\u0000\\u000b\\b\\t\\n\\f\\r\",\"a\":\"\u{7f}\u{2028}/\"}"
        );
    }
}
