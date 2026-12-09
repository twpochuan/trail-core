mod input;

use input::{Command, Options};
use serde::Serialize;
use std::fmt::Display;
use std::io::{self, Write};
use std::process::ExitCode;
use trail_store::{Store, StoreError};

#[derive(Serialize)]
struct Failure {
    code: &'static str,
    message: String,
}

impl Failure {
    fn new(code: &'static str, message: impl Display) -> Self {
        Self {
            code,
            message: message.to_string(),
        }
    }
}

impl From<StoreError> for Failure {
    fn from(error: StoreError) -> Self {
        Self::new(error.code(), error)
    }
}

impl From<io::Error> for Failure {
    fn from(error: io::Error) -> Self {
        Self::new("io_error", error)
    }
}

fn run(args: Options, output: &mut impl Write) -> Result<(), Failure> {
    match args.command {
        Command::Help => writeln!(output, "{}", input::USAGE)?,
        Command::Init => {
            Store::init(&args.store)?;
            writeln!(output, "{}", serde_json::json!({"code":"ok"}))?;
        }
        Command::Ingest(file) => {
            let raw = input::read_input(&file)?;
            let result = Store::open(&args.store)?.ingest(&raw)?;
            let coordinate = serde_json::json!({
                "origin_store_id": result.origin_store_id,
                "object_ulid": result.object_ulid,
                "revision_id": result.revision_id,
            });
            writeln!(output, "{coordinate}")?;
        }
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
