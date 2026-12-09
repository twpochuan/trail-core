use std::ffi::{OsStr, OsString};
use std::io::{self, Read};
use std::path::PathBuf;

pub(crate) const USAGE: &str = "\
trail [--store DIR] [--json] COMMAND

Commands:
  init [--journal wal|delete]        Initialize a local store
  event ingest FILE|-               Ingest one complete Draft 2 event body
  event import FILE|-               Atomically import an event packet
  event export                      Export the full verified event history
  event get ORIGIN ULID [--rev ID]   List current heads or read an exact revision
  event incoming ORIGIN ULID --rev ID  Find relationships targeting a revision
  alias lookup FILE|-               Resolve an exact string annotation
  ref get KEY                       Read the local ref generation and target
  ref cas FILE|-                    Apply or replay a conditional ref update

The default store directory is .trail/store.";

pub(crate) struct Options {
    pub(crate) store: PathBuf,
    pub(crate) command: Command,
}

pub(crate) enum Command {
    Help,
    Init(Option<bool>),
    Import(OsString),
    Export,
    Heads(String, String),
    Incoming(String, String, String),
    Alias(OsString),
    RefGet(String),
    RefCas(OsString),
    Ingest(OsString),
    Get {
        origin: String,
        object: String,
        revision: String,
    },
}

pub(crate) fn parse(mut args: impl Iterator<Item = OsString>) -> Result<Options, &'static str> {
    let mut store = None;
    let mut words = Vec::new();
    let mut options = true;
    while let Some(word) = args.next() {
        match (options, word.to_str()) {
            (true, Some("--")) => options = false,
            (true, Some("--store")) => {
                if store.is_some() {
                    return Err("--store was specified twice");
                }
                let path = args
                    .next()
                    .filter(|s| !s.is_empty())
                    .ok_or("--store needs a directory")?;
                store = Some(PathBuf::from(path));
            }
            (true, Some("--json")) => {}
            _ => words.push(word),
        }
    }
    let text = |word: &OsStr| {
        word.to_str()
            .map(String::from)
            .ok_or("expected a UTF-8 argument")
    };
    let command = match words.as_slice() {
        [] => Command::Help,
        [cmd] if cmd == "help" || cmd == "--help" || cmd == "-h" => Command::Help,
        [cmd] if cmd == "init" => Command::Init(None),
        [op, flag, journal] if op == "init" && flag == "--journal" => {
            let wal = match journal.to_str() {
                Some("wal") => true,
                Some("delete") => false,
                _ => return Err("expected --journal wal or delete"),
            };
            Command::Init(Some(wal))
        }
        [group, op, file] if group == "event" && op == "import" => Command::Import(file.clone()),
        [group, op] if group == "event" && op == "export" => Command::Export,
        [group, op, origin, object] if group == "event" && op == "get" => {
            Command::Heads(text(origin)?, text(object)?)
        }
        [group, op, origin, object, flag, rev]
            if group == "event" && op == "incoming" && flag == "--rev" =>
        {
            Command::Incoming(text(origin)?, text(object)?, text(rev)?)
        }
        [group, op, file] if group == "alias" && op == "lookup" => Command::Alias(file.clone()),
        [group, op, key] if group == "ref" && op == "get" => Command::RefGet(text(key)?),
        [group, op, file] if group == "ref" && op == "cas" => Command::RefCas(file.clone()),
        [group, op, file] if group == "event" && op == "ingest" => Command::Ingest(file.clone()),
        [group, op, origin, object, flag, revision]
            if group == "event" && op == "get" && flag == "--rev" =>
        {
            Command::Get {
                origin: origin.to_str().ok_or("invalid origin string")?.to_owned(),
                object: object.to_str().ok_or("invalid object string")?.to_owned(),
                revision: revision
                    .to_str()
                    .ok_or("invalid revision string")?
                    .to_owned(),
            }
        }
        _ => return Err("unrecognized command or arguments; run trail --help"),
    };
    Ok(Options {
        store: store.unwrap_or_else(|| PathBuf::from(".trail/store")),
        command,
    })
}

pub(crate) fn read_input(file: &OsStr) -> io::Result<Vec<u8>> {
    if file == "-" {
        let mut bytes = Vec::new();
        io::stdin().lock().read_to_end(&mut bytes)?;
        Ok(bytes)
    } else {
        std::fs::read(file)
    }
}
