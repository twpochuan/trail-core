use std::ffi::{OsStr, OsString};
use std::fmt;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

#[derive(Debug)]
pub(crate) struct GitError {
    pub(crate) code: &'static str,
    detail: String,
}

impl GitError {
    pub(super) fn new(code: &'static str, detail: impl Into<String>) -> Self {
        Self {
            code,
            detail: detail.into(),
        }
    }
    pub(super) fn io(error: io::Error) -> Self {
        Self::new("git_error", error.to_string())
    }
    fn failed(out: &Output) -> Self {
        Self::new("git_error", String::from_utf8_lossy(&out.stderr).trim_end())
    }
}
impl fmt::Display for GitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.detail)
    }
}

pub(super) struct Git {
    exe: OsString,
    repo: PathBuf,
    pub(super) format: String,
}

pub(super) fn record_content(bytes: &[u8]) -> &[u8] {
    bytes
        .strip_suffix(b"\r\n")
        .or_else(|| bytes.strip_suffix(b"\n"))
        .unwrap_or(bytes)
}

pub(super) fn line(bytes: &[u8]) -> Result<&str, GitError> {
    let content = record_content(bytes);
    std::str::from_utf8(content).map_err(|_| GitError::new("git_error", "Invalid Git response"))
}

pub(super) fn is_oid(value: &str, len: usize) -> bool {
    value.len() == len
        && value
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

impl Git {
    pub(super) fn connect(exe: &OsStr, repo: &Path) -> Result<Self, GitError> {
        let probe = Command::new(exe)
            .args(["--no-lazy-fetch", "--version"])
            .output()
            .map_err(|e| GitError::new("git_unavailable", e.to_string()))?;
        if !probe.status.success() {
            return Err(GitError::new(
                "git_unsupported",
                "Selected Git must support --no-lazy-fetch",
            ));
        }
        let mut git = Self {
            exe: exe.to_owned(),
            repo: repo.to_owned(),
            format: String::new(),
        };
        let out = git.run(&["rev-parse", "--show-object-format=storage"])?;
        let format = line(&out)?;
        if !matches!(format, "sha1" | "sha256") {
            return Err(GitError::new("git_error", "Unknown Git object format"));
        }
        git.format = format.to_owned();
        Ok(git)
    }

    fn command(&self, args: &[&str]) -> Command {
        let mut command = Command::new(&self.exe);
        // A hook may export bindings for its own checkout. Select ours with -C.
        for key in [
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_COMMON_DIR",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES",
            "GIT_IMPLICIT_WORK_TREE",
            "GIT_GRAFT_FILE",
            "GIT_SHALLOW_FILE",
            "GIT_PREFIX",
            "GIT_INTERNAL_SUPER_PREFIX",
            "GIT_NAMESPACE",
            "GIT_CONFIG",
            "GIT_CONFIG_COUNT",
            "GIT_CONFIG_PARAMETERS",
        ] {
            command.env_remove(key);
        }
        command
            .env("LC_ALL", "C")
            .args(["--no-lazy-fetch", "--no-replace-objects", "-C"])
            .arg(&self.repo)
            .args(args);
        command
    }

    pub(super) fn run(&self, args: &[&str]) -> Result<Vec<u8>, GitError> {
        let out = self.command(args).output().map_err(GitError::io)?;
        if !out.status.success() {
            return Err(GitError::failed(&out));
        }
        Ok(out.stdout)
    }

    fn width(&self) -> usize {
        if self.format == "sha1" {
            40
        } else {
            64
        }
    }

    pub(super) fn resolve(&self, selector: &str) -> Result<Option<String>, GitError> {
        if selector.is_empty() {
            return Ok(None);
        }
        let expr = format!("{selector}^{{commit}}");
        let out = self
            .command(&[
                "rev-parse",
                "--verify",
                "--quiet",
                "--end-of-options",
                &expr,
            ])
            .output()
            .map_err(GitError::io)?;
        if out.status.code() == Some(1) {
            // Even --quiet reports a wrong type. Keep additional diagnostics
            // (including object corruption) as hard failures.
            let message = record_content(&out.stderr);
            if message.is_empty() || ["blob", "tree"].iter().any(|kind| {
                message == format!("error: {expr}: expected commit type, but the object dereferences to {kind} type").as_bytes()
            }) {
                return Ok(None);
            }
        }
        if !out.status.success() || !out.stderr.is_empty() {
            return Err(GitError::failed(&out));
        }
        let value = line(&out.stdout)?;
        if !is_oid(value, self.width()) {
            return Err(GitError::new("git_error", "Malformed resolved commit ID"));
        }
        Ok(Some(value.to_owned()))
    }

    pub(super) fn unborn(&self) -> Result<bool, GitError> {
        let sym = self
            .command(&["symbolic-ref", "-q", "HEAD"])
            .output()
            .map_err(GitError::io)?;
        if sym.status.code() == Some(1) {
            return Ok(false);
        }
        if !sym.status.success() {
            return Err(GitError::failed(&sym));
        }
        let name = line(&sym.stdout)?;
        let out = self
            .command(&["show-ref", "--verify", "--quiet", name])
            .output()
            .map_err(GitError::io)?;
        match out.status.code() {
            Some(1) if out.stderr.is_empty() => Ok(true),
            Some(0) => Ok(false),
            _ => Err(GitError::failed(&out)),
        }
    }

    /// A missing-object record is distinct from an I/O, permission or object corruption error.
    pub(super) fn object(&self, oid: &str, ty: &str) -> Result<Vec<u8>, GitError> {
        if !is_oid(oid, self.width()) {
            return Err(GitError::new("invalid_anchor", "Invalid object ID"));
        }
        let mut child = self
            .command(&["cat-file", "--batch-check=%(objecttype)"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(GitError::io)?;
        writeln!(child.stdin.take().expect("piped stdin"), "{oid}").map_err(GitError::io)?;
        let out = child.wait_with_output().map_err(GitError::io)?;
        if !out.status.success() || !out.stderr.is_empty() {
            return Err(GitError::failed(&out));
        }
        let reply = line(&out.stdout)?;
        if reply == format!("{oid} missing") {
            return Err(GitError::new(
                if ty == "commit" {
                    "commit_unavailable"
                } else {
                    "object_unavailable"
                },
                format!("Missing {ty} {oid}"),
            ));
        }
        if reply != ty {
            return Err(GitError::new(
                if ty == "commit" {
                    "commit_unavailable"
                } else {
                    "git_error"
                },
                format!("Expected {ty} {oid}, found {reply}"),
            ));
        }
        self.run(&["cat-file", ty, oid])
    }

    pub(super) fn walk(&self, commit: &str, path: &str) -> Result<Entry, GitError> {
        if !trail_model::valid_git_path(path) {
            return Err(GitError::new(
                "invalid_path",
                "Expected a root-relative Git path",
            ));
        }
        let bytes = self.object(commit, "commit")?;
        let tree = bytes
            .split(|&b| b == b'\n')
            .next()
            .and_then(|l| l.strip_prefix(b"tree "))
            .and_then(|l| std::str::from_utf8(l).ok())
            .filter(|s| is_oid(s, self.width()))
            .ok_or_else(|| GitError::new("git_error", "Invalid Git commit tree header"))?;
        let mut oid = tree.to_string();
        let mut parts = path.split('/').peekable();
        while let Some(part) = parts.next() {
            let tree = self.object(&oid, "tree")?;
            let Some((ty, found)) = lookup(&tree, part.as_bytes(), self.width() / 2)
                .map_err(|e| GitError::new("git_error", e))?
            else {
                return Ok(Entry::Missing);
            };
            if parts.peek().is_none() && ty == "file" {
                return Ok(Entry::File(found));
            }
            if parts.peek().is_none() || ty != "tree" {
                return Ok(Entry::Other(part.to_owned(), ty));
            }
            oid = found;
        }
        Err(GitError::new("invalid_path", "Empty Git path"))
    }
}

pub(super) enum Entry {
    File(String),
    Missing,
    Other(String, &'static str),
}
impl Entry {
    pub(super) fn file(self) -> Result<String, GitError> {
        match self {
            Self::File(oid) => Ok(oid),
            Self::Missing => Err(GitError::new(
                "path_missing",
                "The path is absent in the selected tree",
            )),
            Self::Other(part, ty) => Err(GitError::new(
                "unsupported_entry_type",
                format!("{part} is a {ty}"),
            )),
        }
    }
}

/// Decode a binary tree without decoding unrelated entry names as text.
pub(crate) fn lookup(
    raw: &[u8],
    name: &[u8],
    oid_size: usize,
) -> Result<Option<(&'static str, String)>, &'static str> {
    let mut rest = raw;
    while !rest.is_empty() {
        let (mode, after_mode) = field(rest, b' ')?;
        let (entry, after_name) = field(after_mode, 0)?;
        let (oid, tail) = after_name
            .split_at_checked(oid_size)
            .ok_or("Truncated tree object ID")?;
        if entry == name {
            let ty = match mode {
                b"100644" | b"100755" => "file",
                b"40000" => "tree",
                b"120000" => "symlink",
                b"160000" => "gitlink",
                _ => return Err("Invalid mode in Git tree"),
            };
            const HEX: &[u8; 16] = b"0123456789abcdef";
            let mut hex = String::with_capacity(oid_size * 2);
            for &byte in oid {
                hex.push(HEX[(byte >> 4) as usize] as char);
                hex.push(HEX[(byte & 15) as usize] as char);
            }
            return Ok(Some((ty, hex)));
        }
        rest = tail;
    }
    Ok(None)
}

fn field(bytes: &[u8], delimiter: u8) -> Result<(&[u8], &[u8]), &'static str> {
    let end = bytes
        .iter()
        .position(|&b| b == delimiter)
        .ok_or("Truncated Git tree entry")?;
    if end == 0 {
        return Err("Empty Git tree entry field");
    }
    Ok((&bytes[..end], &bytes[end + 1..]))
}

/// Seek once through the original LF-delimited bytes. Retain the last selected terminator.
pub(crate) fn passage(bytes: &[u8], [first, last]: [u64; 2]) -> Option<&[u8]> {
    if first == 0 || last < first {
        return None;
    }
    let mut offset = 0;
    let mut start = 0;
    for (i, line) in bytes.split_inclusive(|&byte| byte == b'\n').enumerate() {
        if line.is_empty() {
            break;
        }
        let number = i as u64 + 1;
        if number == first {
            start = offset;
        }
        offset += line.len();
        if number == last {
            return Some(&bytes[start..offset]);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::line;

    #[test]
    fn git_text_accepts_lf_and_crlf_and_preserves_payload_whitespace() {
        assert_eq!(line(b"sha256\r\n").unwrap(), "sha256");
        assert_eq!(line(b"sha1\n").unwrap(), "sha1");
        assert_eq!(line(b"repo \r\r\n").unwrap(), "repo \r");
    }
}
