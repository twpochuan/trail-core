use crate::brief;
use crate::git::{self, GitError, GitReader};
use crate::input::{read_input, Brief, GitOptions};
use serde::de::DeserializeOwned;
use serde::Deserialize;
use serde_json::{json, Value};
use std::ffi::OsStr;
use std::io::{self, Write};
use std::path::Path;
use trail_model::{parse_json, Coordinate, GitAnchor, WireError};
use trail_store::{Store, StoreError};

pub(crate) struct ClientError {
    pub(crate) code: &'static str,
    pub(crate) message: String,
}

fn invalid(message: impl Into<String>) -> ClientError {
    ClientError {
        code: "invalid_request",
        message: message.into(),
    }
}

impl From<StoreError> for ClientError {
    fn from(error: StoreError) -> Self {
        Self {
            code: error.code(),
            message: error.to_string(),
        }
    }
}

impl From<GitError> for ClientError {
    fn from(error: GitError) -> Self {
        Self {
            code: error.code,
            message: error.to_string(),
        }
    }
}

impl From<io::Error> for ClientError {
    fn from(error: io::Error) -> Self {
        Self {
            code: "io_error",
            message: error.to_string(),
        }
    }
}

fn bind(options: &GitOptions) -> Result<GitReader, GitError> {
    GitReader::bind(
        &options.executable,
        &options.repo,
        options.id.as_deref(),
        &options.binding,
    )
}

fn read(file: &OsStr) -> Result<Value, ClientError> {
    parse_json(&read_input(file)?).map_err(|err| match err {
        WireError::ResourceLimit => ClientError {
            code: err.code(),
            message: err.to_string(),
        },
        _ => invalid(err.to_string()),
    })
}

fn decode<T: DeserializeOwned>(value: Value) -> Result<T, ClientError> {
    serde_json::from_value(value).map_err(|err| invalid(err.to_string()))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Source {
    path: String,
    lines: Option<[u64; 2]>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Decision {
    cites: Vec<Value>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Review {
    stance: String,
    to: Value,
}

fn existing(store: &Store, value: &Value) -> Result<Coordinate, ClientError> {
    let key =
        Coordinate::try_from(value).map_err(|_| invalid("Expected a full revision coordinate"))?;
    if !store.contains(&key)? {
        return Err(ClientError {
            code: "revision_not_found",
            message: "No revision exists at this coordinate".into(),
        });
    }
    Ok(key)
}

fn required(payload: &mut serde_json::Map<String, Value>, key: &str) -> Result<Value, ClientError> {
    payload
        .remove(key)
        .ok_or_else(|| invalid(format!("Missing {key}")))
}

fn publish(
    store: &mut Store,
    options: &GitOptions,
    kind: &str,
    raw: Value,
) -> Result<Value, ClientError> {
    let Value::Object(mut payload) = raw else {
        return Err(invalid("Expected an object"));
    };
    let actor = required(&mut payload, "actor")?;
    let actor_type = payload
        .remove("actor_type")
        .unwrap_or_else(|| json!("human"));
    let text = required(&mut payload, "text")?;
    let mut annotations = json!({});
    if let Some(alias) = payload.remove("alias") {
        annotations["brief/alias"] = alias;
    }
    let (object, parents) = match payload.remove("parent") {
        None => (store.new_object_key()?, json!([])),
        Some(parent) => {
            let key = existing(store, &parent)?;
            (
                json!({"origin_store_id":key.origin_store_id,"object_ulid":key.object_ulid}),
                json!([key.revision_id]),
            )
        }
    };
    let fields = Value::Object(payload);
    let edges = match kind {
        "brief/source" => {
            let req: Source = decode(fields)?;
            let git = bind(options)?;
            let anchor = git.pin(&options.at, &req.path, req.lines)?;
            annotations["core/anchors"] = json!([anchor]);
            vec![]
        }
        "brief/decision" => {
            let req: Decision = decode(fields)?;
            req.cites
                .into_iter()
                .map(|to| json!({"verb":"cites","to":to}))
                .collect()
        }
        "brief/review" => {
            let req: Review = decode(fields)?;
            if !matches!(req.stance.as_str(), "verifies" | "contradicts") {
                return Err(invalid("Review stance must be verifies or contradicts"));
            }
            vec![json!({"verb":req.stance,"to":req.to})]
        }
        _ => unreachable!(),
    };
    let body = json!({"format":"trail-core/event/2-draft","object":object,
        "origin":{"type":actor_type,"actor_id":actor},"text":text,"kind":kind,"parents":parents,
        "annotations":annotations,"edges":edges});
    Ok(json!(store.ingest_value(body)?))
}

pub(crate) fn run(
    command: Brief,
    directory: &Path,
    options: &GitOptions,
    out: &mut impl Write,
) -> Result<(), ClientError> {
    let result = match command {
        Brief::Declare(id) => {
            git::declare(&options.executable, &options.repo, &id)?;
            json!({"repo_id":id})
        }
        Brief::Open(file) => {
            let anchor = read(&file)?;
            if anchor["target"]["scheme"] != "git-path" {
                return Err(ClientError {
                    code: "unsupported_scheme",
                    message: "Expected a git-path anchor".into(),
                });
            }
            let anchor = GitAnchor::try_from(&anchor).map_err(|e| invalid(e.to_string()))?;
            out.write_all(&bind(options)?.open(&anchor)?)?;
            return Ok(());
        }
        Brief::Source(ref file) | Brief::Decide(ref file) | Brief::Review(ref file) => {
            let kind = match command {
                Brief::Source(_) => "brief/source",
                Brief::Decide(_) => "brief/decision",
                _ => "brief/review",
            };
            publish(&mut Store::open(directory)?, options, kind, read(file)?)?
        }
        Brief::Check(_) | Brief::Path(_) => {
            let mut store = Store::open(directory)?;
            let git = bind(options)?;
            let (facts, path) = match command {
                Brief::Check(file) => {
                    let key = existing(&store, &read(&file)?)?;
                    (
                        store.brief_for_object(&key.origin_store_id, &key.object_ulid)?,
                        None,
                    )
                }
                Brief::Path(raw) => {
                    let path = raw.into_string().map_err(|_| ClientError {
                        code: "unsupported_path_encoding",
                        message: "The requested path is not UTF-8".into(),
                    })?;
                    (store.brief_for_path(git.id(), &path)?, Some(path))
                }
                _ => unreachable!(),
            };
            let observations = brief::observe(&facts, &git, &options.at, path.as_deref())?;
            let report = brief::assemble(&facts, &observations);
            serde_json::to_writer(&mut *out, &report).map_err(io::Error::other)?;
            writeln!(out)?;
            return Ok(());
        }
    };
    writeln!(out, "{result}")?;
    Ok(())
}
