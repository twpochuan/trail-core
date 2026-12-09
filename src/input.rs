use std::ffi::{OsStr, OsString};
use std::io::{self, Read};
use std::path::PathBuf;

pub(crate) const USAGE: &str = "\
trail [--store DIR] [--json] COMMAND

Commands:
  init                              Initialize a local store
  event ingest FILE|-               Ingest one complete Draft 2 event body
  event get ORIGIN ULID --rev ID    Read the exact immutable revision

The default store directory is .trail/store.";

pub(crate) struct Options {
    pub(crate) store: PathBuf,
    pub(crate) command: Command,
}

pub(crate) enum Command {
    Help,
    Init,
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
    let command = match words.as_slice() {
        [] => Command::Help,
        [cmd] if cmd == "help" || cmd == "--help" || cmd == "-h" => Command::Help,
        [cmd] if cmd == "init" => Command::Init,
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
