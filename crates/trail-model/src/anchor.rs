use alloc::string::String;
use serde::Serialize;
use serde_json::Value;

use crate::wire::WireError::InvalidEvent;
use crate::wire::{exact_fields, is_uuid, lower_hex, string_field, WireError};

#[derive(Debug, PartialEq, Eq, PartialOrd, Ord, Serialize)]
pub struct GitAnchor {
    pub target: GitTarget,
    pub at: GitPin,
}

#[derive(Debug, PartialEq, Eq, PartialOrd, Ord, Serialize)]
pub struct GitTarget {
    pub scheme: String,
    pub repo: String,
    pub path: String,
}

#[derive(Debug, PartialEq, Eq, PartialOrd, Ord, Serialize)]
pub struct GitPin {
    pub object_format: String,
    pub commit: String,
    pub blob: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lines: Option<[u64; 2]>,
}

pub fn validate_anchors(value: &Value) -> Result<(), WireError> {
    for anchor in value.as_array().ok_or(InvalidEvent)? {
        match anchor["target"]["scheme"].as_str() {
            Some("git-path") => {
                GitAnchor::try_from(anchor)?;
            }
            Some(other) if !other.is_empty() && anchor["at"].is_object() => {}
            _ => return Err(InvalidEvent),
        }
    }
    Ok(())
}

/// Git paths are exact, root-relative names. Never normalize user input.
pub fn valid_git_path(path: &str) -> bool {
    !path.contains('\0') && !path.split('/').any(|part| matches!(part, "" | "." | ".."))
}

impl TryFrom<&Value> for GitAnchor {
    type Error = WireError;

    fn try_from(value: &Value) -> Result<Self, WireError> {
        let target = exact_fields(&value["target"], &["scheme", "repo", "path"])?;
        let path = string_field(target, "path")?;
        let repo = string_field(target, "repo")?;
        if target["scheme"] != "git-path" || !is_uuid(repo) || !valid_git_path(path) {
            return Err(InvalidEvent);
        }
        let at = value["at"].as_object().ok_or(InvalidEvent)?;
        let format = string_field(at, "object_format")?;
        let width = match format {
            "sha1" => 40,
            "sha256" => 64,
            _ => return Err(InvalidEvent),
        };
        let oid = |key| {
            let s = string_field(at, key)?;
            if s.len() != width || !s.bytes().all(lower_hex) {
                return Err(InvalidEvent);
            }
            Ok(String::from(s))
        };
        let lines = if let Some(lines) = at.get("lines") {
            let [first, last] = lines.as_array().ok_or(InvalidEvent)?.as_slice() else {
                return Err(InvalidEvent);
            };
            let first = first.as_u64().ok_or(InvalidEvent)?;
            let last = last.as_u64().ok_or(InvalidEvent)?;
            if first == 0 || first > last {
                return Err(InvalidEvent);
            }
            Some([first, last])
        } else {
            None
        };
        if at.len() != 3 + usize::from(lines.is_some()) {
            return Err(InvalidEvent);
        }
        Ok(Self {
            target: GitTarget {
                scheme: "git-path".into(),
                repo: repo.into(),
                path: path.into(),
            },
            at: GitPin {
                object_format: format.into(),
                commit: oid("commit")?,
                blob: oid("blob")?,
                lines,
            },
        })
    }
}
