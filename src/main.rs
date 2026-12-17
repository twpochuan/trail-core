#![forbid(unsafe_code)]

mod brief;
mod client;
mod git;
mod git_tree;
mod input;

use input::{Command, Options};
use serde::Serialize;
use std::fmt::Display;
use std::fs;
use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;
use trail_store::{Store, StoreError};

#[derive(Serialize)]
struct Failure {
    code: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    message: Option<String>,
}

impl Failure {
    fn new(code: &'static str, message: impl Display) -> Self {
        Self {
            code,
            message: Some(message.to_string()),
        }
    }
}

impl From<StoreError> for Failure {
    fn from(error: StoreError) -> Self {
        match error.code() {
            "invalid_request"
            | "authority_mismatch"
            | "request_id_conflict"
            | "generation_conflict"
            | "target_not_found"
            | "generation_exhausted" => Self {
                code: error.code(),
                message: None,
            },
            _ => Self::new(error.code(), error),
        }
    }
}

impl From<io::Error> for Failure {
    fn from(error: io::Error) -> Self {
        Self::new("io_error", error)
    }
}

fn is_default_store(dir: &Path) -> io::Result<bool> {
    let path = std::path::absolute(dir)?;
    if !path.ends_with(input::DEFAULT_STORE) {
        return Ok(false);
    }
    // Resolve short and long checkout names on Windows. Leave .trail and
    // store unresolved so the directory checks below still reject symlinks.
    let Some(root) = path.parent().and_then(Path::parent) else {
        return Ok(false);
    };
    let cwd = fs::canonicalize(".")?;
    Ok(root.canonicalize().is_ok_and(|dir| dir == cwd))
}

fn protect_default_store(dir: &Path) -> io::Result<()> {
    // Never follow a checkout symlink to create an ignore rule outside the store.
    for path in [Path::new(".trail"), dir] {
        match fs::create_dir(path) {
            Ok(()) => {}
            Err(e)
                if e.kind() == io::ErrorKind::AlreadyExists
                    && fs::symlink_metadata(path)?.is_dir() => {}
            Err(e) => return Err(e),
        }
    }
    let ignore = dir.join(".gitignore");
    match fs::File::create_new(&ignore) {
        Ok(mut file) => writeln!(file, "*"),
        Err(e)
            if e.kind() == io::ErrorKind::AlreadyExists
                && fs::symlink_metadata(ignore)?.is_file() =>
        {
            Ok(())
        }
        Err(e) => Err(e),
    }
}

fn run(args: Options, output: &mut impl Write) -> Result<(), Failure> {
    match args.command {
        Command::Brief(cmd) => client::run(cmd, &args.store, &args.git, output)
            .map_err(|error| Failure::new(error.code, error.message))?,
        Command::Help => writeln!(output, "{}", input::USAGE)?,
        Command::Init(journal) => {
            if is_default_store(&args.store)? {
                protect_default_store(&args.store)?;
            }
            Store::init_with_journal(&args.store, journal)?;
            writeln!(output, "{}", serde_json::json!({"code":"ok"}))?;
        }
        Command::Check => writeln!(output, "{}", Store::open(&args.store)?.check()?)?,
        Command::Backup(dir) | Command::Restore(dir) => {
            if is_default_store(&dir)? {
                protect_default_store(&dir)?;
            }
            let report = Store::copy_verified(&args.store, &dir)?;
            writeln!(output, "{report}")?;
        }
        Command::Rebuild => {
            Store::open(&args.store)?.rebuild_indexes()?;
            writeln!(output, "{}", serde_json::json!({"code":"ok"}))?;
        }
        Command::Ingest(file) => {
            let raw = input::read_input(&file)?;
            let result = Store::open(&args.store)?.ingest(&raw)?;
            writeln!(output, "{}", serde_json::json!(result))?;
        }
        Command::Import(file) => {
            let count = Store::open(&args.store)?.import_packet(&input::read_input(&file)?)?;
            writeln!(output, "{}", serde_json::json!({"inserted": count}))?;
        }
        Command::Export => writeln!(output, "{}", Store::open(&args.store)?.export_packet()?)?,
        Command::Cut => writeln!(output, "{}", Store::open(&args.store)?.event_cut()?)?,
        Command::Page(file) => {
            let request = input::read_input(&file)?;
            writeln!(
                output,
                "{}",
                Store::open(&args.store)?.event_page(&request)?
            )?;
        }
        Command::Heads(origin, object) => writeln!(
            output,
            "{}",
            Store::open(&args.store)?.heads(&origin, &object)?
        )?,
        Command::Incoming(origin, object, rev) => writeln!(
            output,
            "{}",
            Store::open(&args.store)?.incoming(&origin, &object, &rev)?
        )?,
        Command::Alias(file) => writeln!(
            output,
            "{}",
            Store::open(&args.store)?.lookup_alias(&input::read_input(&file)?)?
        )?,
        Command::RefGet(key) => writeln!(output, "{}", Store::open(&args.store)?.ref_get(&key)?)?,
        Command::RefReceipt(file) => {
            let request = input::read_input(&file)?;
            writeln!(
                output,
                "{}",
                Store::read_ref_receipt(&args.store, &request)?
            )?;
        }
        Command::RefCas(file) => writeln!(
            output,
            "{}",
            Store::open(&args.store)?.ref_cas(&input::read_input(&file)?)?
        )?,
        Command::Get {
            origin,
            object,
            revision,
        } => {
            let bytes = Store::open(&args.store)?.get(&origin, &object, &revision)?;
            output.write_all(&bytes)?;
            output.write_all(b"\n")?;
        }
    }
    Ok(())
}

fn main() -> ExitCode {
    let result = input::parse(std::env::args_os().skip(1))
        .map_err(|msg| Failure::new("invalid_arguments", msg))
        .and_then(|args| run(args, &mut io::stdout().lock()));
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(failure) => {
            let mut stderr = io::stderr().lock();
            let _ = serde_json::to_writer(&mut stderr, &failure);
            let _ = writeln!(stderr);
            ExitCode::FAILURE
        }
    }
}
