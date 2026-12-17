use std::ffi::{OsStr, OsString};
use std::io::{self, Read};
use std::path::PathBuf;

pub(crate) const DEFAULT_STORE: &str = ".trail/store";

pub(crate) const USAGE: &str = "\
trail [--store DIR] [--json] COMMAND

Commands:
  init [--journal wal|delete]        Initialize a local store
  store check                       Verify history, authority and derived lookups
  store backup DIR                  Write a verified snapshot to a fresh location
  store restore DIR                 Copy a backup to an isolated fresh location
  store rebuild                     Rebuild derived lookups from verified records
  event ingest FILE|-               Ingest one complete Draft 2 event body
  event import FILE|-               Atomically import an event packet
  event export                      Export the complete event history as a packet
  event cut                         Retain the current event set for paging
  event page FILE|-                 Read a bounded page at a retained cut
  event get ORIGIN ULID [--rev ID]   List current heads or read an exact revision
  event incoming ORIGIN ULID --rev ID  Find relationships targeting a revision
  alias lookup FILE|-               Resolve an exact string annotation
  ref get KEY                       Read the local ref generation and target
  ref receipt FILE|-                Look up an accepted request without retrying it
  ref cas FILE|-                    Apply or replay a conditional ref update
  repo init UUID                    Write a Git repository identity declaration
  brief source|decide|review FILE|- Publish a source, decision or attributed review
  brief check --coordinate FILE|-    Report current heads starting from a revision
  brief check --path PATH            Find current evidence for a logical path
  brief open FILE|-                 Write the pinned historical passage as raw bytes

Git options: --repo DIR, --git EXE, --repo-id UUID, --binding REV, --at REV.

The default store directory is .trail/store.";

pub(crate) struct Options {
    pub(crate) store: PathBuf,
    pub(crate) command: Command,
    pub(crate) git: GitOptions,
}

pub(crate) struct GitOptions {
    pub(crate) executable: OsString,
    pub(crate) repo: PathBuf,
    pub(crate) id: Option<String>,
    pub(crate) binding: String,
    pub(crate) at: String,
}

pub(crate) enum Brief {
    Declare(String),
    Source(OsString),
    Decide(OsString),
    Review(OsString),
    Check(OsString),
    Path(OsString),
    Open(OsString),
}

pub(crate) enum Command {
    Brief(Brief),
    Help,
    Init(Option<bool>),
    Check,
    Backup(PathBuf),
    Restore(PathBuf),
    Rebuild,
    Import(OsString),
    Export,
    Cut,
    Page(OsString),
    Heads(String, String),
    Incoming(String, String, String),
    Alias(OsString),
    RefGet(String),
    RefReceipt(OsString),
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
    let mut git = GitOptions {
        executable: std::env::var_os("TRAIL_GIT").unwrap_or_else(|| "git".into()),
        repo: ".".into(),
        id: None,
        binding: "HEAD".into(),
        at: "HEAD".into(),
    };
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
            (true, Some(key @ ("--repo" | "--git" | "--repo-id" | "--binding" | "--at"))) => {
                let val = args
                    .next()
                    .filter(|s| !s.is_empty())
                    .ok_or("Git option needs a value")?;
                match key {
                    "--repo" => git.repo = val.into(),
                    "--git" => git.executable = val,
                    "--repo-id" => git.id = Some(val.into_string().map_err(|_| "invalid repo id")?),
                    "--binding" => {
                        git.binding = val.into_string().map_err(|_| "invalid binding selector")?
                    }
                    _ => {
                        git.at = val
                            .into_string()
                            .map_err(|_| "invalid comparison selector")?
                    }
                }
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
        [g, cmd, id] if g == "repo" && cmd == "init" => Command::Brief(Brief::Declare(text(id)?)),
        [g, cmd, f] if g == "brief" => Command::Brief(match cmd.to_str() {
            Some("source") => Brief::Source(f.clone()),
            Some("decide") => Brief::Decide(f.clone()),
            Some("review") => Brief::Review(f.clone()),
            Some("open") => Brief::Open(f.clone()),
            _ => return Err("unknown brief operation"),
        }),
        [g, cmd, flag, arg] if g == "brief" && cmd == "check" => {
            Command::Brief(match flag.to_str() {
                Some("--coordinate") => Brief::Check(arg.clone()),
                Some("--path") => Brief::Path(arg.clone()),
                _ => return Err("expected --coordinate or --path"),
            })
        }
        [] => Command::Help,
        [cmd] if cmd == "help" || cmd == "--help" || cmd == "-h" => Command::Help,
        [cmd] if cmd == "init" => Command::Init(None),
        [g, op] if g == "store" && op == "check" => Command::Check,
        [g, op] if g == "store" && op == "rebuild" => Command::Rebuild,
        [g, op, dir] if g == "store" && op == "backup" => Command::Backup(dir.into()),
        [g, op, dir] if g == "store" && op == "restore" => Command::Restore(dir.into()),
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
        [g, op] if g == "event" && op == "cut" => Command::Cut,
        [g, op, file] if g == "event" && op == "page" => Command::Page(file.clone()),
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
        [group, op, file] if group == "ref" && op == "receipt" => Command::RefReceipt(file.clone()),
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
        store: store.unwrap_or_else(|| PathBuf::from(DEFAULT_STORE)),
        command,
        git,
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
