pub(crate) use crate::git_tree::GitError;
use crate::git_tree::{is_oid, passage, Entry, Git};
use serde_json::{json, Value};
use std::ffi::OsStr;
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

fn uuid(value: &str) -> bool {
    value.len() == 36
        && value.bytes().enumerate().all(|(i, b)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                b == b'-'
            } else {
                b.is_ascii_digit() || (b'a'..=b'f').contains(&b)
            }
        })
}
fn identity(bytes: &[u8]) -> Result<&str, GitError> {
    let raw = bytes
        .strip_suffix(b"\r\n")
        .or_else(|| bytes.strip_suffix(b"\n"))
        .unwrap_or(bytes);
    std::str::from_utf8(raw)
        .ok()
        .filter(|s| uuid(s))
        .ok_or_else(|| {
            GitError::new(
                "invalid_repo_id",
                "Repository declaration requires one lowercase UUID",
            )
        })
}

pub(crate) struct GitReader {
    git: Git,
    id: String,
    binding: String,
    snapshot: Option<String>,
}

impl GitReader {
    pub(crate) fn bind(
        executable: &OsStr,
        repo: &Path,
        explicit: Option<&str>,
        binding: &str,
    ) -> Result<Self, GitError> {
        let git = Git::connect(executable, repo)?;
        if explicit.is_some_and(|s| !uuid(s)) {
            return Err(GitError::new(
                "invalid_repo_id",
                "Invalid explicit repository ID",
            ));
        }
        let snapshot = git.resolve(binding)?;
        let declared = match &snapshot {
            Some(oid) => match git.walk(oid, ".trail/repo-id")? {
                Entry::File(blob) => Some(identity(&git.object(&blob, "blob")?)?.to_string()),
                Entry::Missing => None,
                Entry::Other(part, ty) => {
                    return Err(GitError::new(
                        "invalid_repo_id",
                        format!("Declaration component {part} is a {ty}"),
                    ))
                }
            },
            None if binding == "HEAD" && git.unborn()? => None,
            None => {
                return Err(GitError::new(
                    "commit_unavailable",
                    "The repository binding commit is unavailable",
                ))
            }
        };
        if let (Some(a), Some(b)) = (declared.as_deref(), explicit) {
            if a != b {
                return Err(GitError::new(
                    "repo_id_mismatch",
                    "Tracked and explicit repository IDs disagree",
                ));
            }
        }
        let id = declared
            .or_else(|| explicit.map(str::to_owned))
            .ok_or_else(|| {
                GitError::new("repo_id_missing", "A repository declaration is required")
            })?;
        Ok(Self {
            git,
            id,
            binding: binding.to_owned(),
            snapshot,
        })
    }

    pub(crate) fn id(&self) -> &str {
        &self.id
    }
    pub(crate) fn format(&self) -> &str {
        &self.git.format
    }
    pub(crate) fn resolve(&self, selector: &str) -> Result<Option<String>, GitError> {
        if selector == self.binding {
            Ok(self.snapshot.clone())
        } else {
            self.git.resolve(selector)
        }
    }
    pub(crate) fn pin(
        &self,
        selector: &str,
        path: &str,
        lines: Option<[u64; 2]>,
    ) -> Result<Value, GitError> {
        let commit = self.resolve(selector)?.ok_or_else(|| {
            GitError::new("commit_unavailable", "Cannot resolve the source commit")
        })?;
        let blob = self.git.walk(&commit, path)?.file()?;
        let mut at = json!({"object_format":self.format(),"commit":commit,"blob":blob});
        if let Some(bounds) = lines {
            let bytes = self.git.object(&blob, "blob")?;
            passage(&bytes, bounds).ok_or_else(range_error)?;
            at["lines"] = json!(bounds);
        }
        Ok(json!({"target":{"scheme":"git-path","repo":self.id,"path":path},"at":at}))
    }
    pub(crate) fn compare(&self, anchor: &Value, commit: Option<&str>) -> Result<Value, GitError> {
        let a = Anchor::parse(anchor, self.id())?;
        if a.format != self.format() {
            return Ok(json!({"status":"object_format_mismatch"}));
        }
        let Some(oid) = commit else {
            return Ok(json!({"status":"commit_unavailable"}));
        };
        Ok(match self.git.walk(oid, a.path) {
            Ok(Entry::File(blob)) => {
                json!({"status":if blob==a.blob {"file_unchanged"} else {"file_changed"}})
            }
            Ok(Entry::Missing) => json!({"status":"path_missing"}),
            Ok(Entry::Other(part, ty)) => {
                json!({"status":"unsupported_entry_type","component":part,"entry_type":ty})
            }
            Err(e) if matches!(e.code, "object_unavailable" | "commit_unavailable") => {
                json!({"status":e.code})
            }
            Err(e) => return Err(e),
        })
    }
    pub(crate) fn open(&self, anchor: &Value) -> Result<Vec<u8>, GitError> {
        let a = Anchor::parse(anchor, self.id())?;
        if a.format != self.format() {
            return Err(GitError::new(
                "object_format_mismatch",
                "The pin uses a different Git object format",
            ));
        }
        let oid = self.git.walk(a.commit, a.path)?.file()?;
        if oid != a.blob {
            return Err(GitError::new(
                "pin_mismatch",
                "Historical tree and claimed blob disagree",
            ));
        }
        let bytes = self.git.object(&oid, "blob")?;
        match a.lines {
            None => Ok(bytes),
            Some(bounds) => passage(&bytes, bounds)
                .map(<[u8]>::to_vec)
                .ok_or_else(range_error),
        }
    }
}

fn range_error() -> GitError {
    GitError::new(
        "invalid_line_range",
        "The line range must identify existing lines",
    )
}

struct Anchor<'a> {
    format: &'a str,
    commit: &'a str,
    blob: &'a str,
    path: &'a str,
    lines: Option<[u64; 2]>,
}
impl<'a> Anchor<'a> {
    fn parse(value: &'a Value, id: &str) -> Result<Self, GitError> {
        let invalid = || GitError::new("invalid_anchor", "Invalid Git anchor");
        let target = &value["target"];
        let at = &value["at"];
        if target["scheme"] != "git-path" || target.as_object().is_none_or(|m| m.len() != 3) {
            return Err(invalid());
        }
        if target["repo"] != id {
            return Err(GitError::new(
                "repo_id_mismatch",
                "Anchor addresses a different repository",
            ));
        }
        let format = at["object_format"].as_str().ok_or_else(invalid)?;
        let width = match format {
            "sha1" => 40,
            "sha256" => 64,
            _ => return Err(invalid()),
        };
        let commit = at["commit"]
            .as_str()
            .filter(|s| is_oid(s, width))
            .ok_or_else(invalid)?;
        let blob = at["blob"]
            .as_str()
            .filter(|s| is_oid(s, width))
            .ok_or_else(invalid)?;
        let path = target["path"].as_str().ok_or_else(invalid)?;
        let lines = match at.get("lines") {
            None => None,
            Some(v) => {
                let [a, b] = v.as_array().ok_or_else(range_error)?.as_slice() else {
                    return Err(range_error());
                };
                let bounds = [
                    a.as_u64().ok_or_else(range_error)?,
                    b.as_u64().ok_or_else(range_error)?,
                ];
                if bounds[0] == 0 || bounds[0] > bounds[1] {
                    return Err(range_error());
                }
                Some(bounds)
            }
        };
        if at
            .as_object()
            .is_none_or(|m| m.len() != 3 + usize::from(lines.is_some()))
        {
            return Err(invalid());
        }
        Ok(Self {
            format,
            commit,
            blob,
            path,
            lines,
        })
    }
}

/// Create a custodian declaration in the worktree. The custodian stages and commits it.
pub(crate) fn declare(executable: &OsStr, repo: &Path, id: &str) -> Result<(), GitError> {
    let reader = GitReader::bind(executable, repo, Some(id), "HEAD")?;
    let bytes = reader.git.run(&["rev-parse", "--show-toplevel"])?;
    #[cfg(unix)]
    let root = {
        use std::os::unix::ffi::OsStrExt;
        // A Unix worktree name can end in a literal CR. Git terminates it with LF.
        PathBuf::from(OsStr::from_bytes(
            bytes.strip_suffix(b"\n").unwrap_or(&bytes),
        ))
    };
    #[cfg(not(unix))]
    let root = PathBuf::from(
        std::str::from_utf8(crate::git_tree::record_content(&bytes)).map_err(|_| {
            GitError::new(
                "unsupported_path_encoding",
                "Worktree path cannot be represented",
            )
        })?,
    );
    let dir = root.join(".trail");
    if let Err(e) = fs::create_dir(&dir) {
        if e.kind() != io::ErrorKind::AlreadyExists {
            return Err(GitError::io(e));
        }
        if !fs::symlink_metadata(&dir).map_err(GitError::io)?.is_dir() {
            return Err(GitError::new(
                "invalid_repo_id",
                "The declaration directory must be a real directory",
            ));
        }
    }
    let path = dir.join("repo-id");
    match fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&path)
    {
        Ok(mut f) => writeln!(f, "{id}").map_err(GitError::io),
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
            if !fs::symlink_metadata(&path).map_err(GitError::io)?.is_file() {
                return Err(GitError::new(
                    "invalid_repo_id",
                    "Existing declaration is not a regular file",
                ));
            }
            if identity(&fs::read(&path).map_err(GitError::io)?)? == id {
                Ok(())
            } else {
                Err(GitError::new(
                    "repo_id_mismatch",
                    "Existing worktree declaration has a different ID",
                ))
            }
        }
        Err(e) => Err(GitError::io(e)),
    }
}
