"""Observe immutable evidence through a real Git executable and the ordinary trail CLI."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from git_environment import isolate_git
from native_cases import finish

ID = "00112233-4455-4677-8899-aabbccddeeff"
OTHER = "00112233-4455-4677-8899-aabbccddee00"
PATH = "docs/A #1%25.md"
BYTES = b"setup\nold passage\r\nlast line"


def result(argv, data=None, code=None):
    p = subprocess.run(argv, input=data, capture_output=True)
    if code:
        assert p.returncode and not p.stdout and json.loads(p.stderr)["code"] == code, (argv, p)
    elif p.returncode:
        raise RuntimeError((argv, p.stderr))
    return p.stdout


def run(binary, git, root, fmt):
    checkout = root / fmt
    checkout.mkdir()
    store = checkout / ".trail/store"

    def g(*words, data=None):
        return result([git, "-C", checkout, "-c", "user.name=Git Witness",
                       "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
                       "-c", "core.autocrlf=false", *words], data=data)

    def trail(*words, body=None, code=None, exe=git):
        return result([binary, "--git", exe, "--repo", checkout, "--store", store, *words],
                      json.dumps(body).encode() if body is not None else None, code)

    g("init", "-q", "--object-format=" + fmt)
    other_repo = root / (fmt + "-hook")
    result([git, "init", "-q", other_repo])
    hook = dict(os.environ, GIT_DIR=str(other_repo / ".git"), GIT_WORK_TREE=str(other_repo))
    subprocess.run([binary, "--git", git, "--repo", checkout, "repo", "init", ID],
                   env=hook, check=True, capture_output=True)
    assert not (other_repo / ".trail/repo-id").exists()
    ignore = store / ".gitignore"
    for args in ([], ["--store", ".trail/store"], ["--store", "./.trail/store"], ["--store", store.resolve()]):
        # Reinitializing an older store must also create the missing ignore file.
        ignore.unlink(missing_ok=True)
        subprocess.run([binary, *args, "init"], cwd=checkout, check=True, capture_output=True)
        assert (store / "trail.sqlite3").is_file()
        assert ignore.read_bytes() == b"*\n"
        untracked = g("ls-files", "--others", "--exclude-standard", "-z")
        assert untracked == b".trail/repo-id\0", (args, checkout, untracked)
    custom = b"# Keep my rule\r\n*\r\n"
    ignore.write_bytes(custom)
    subprocess.run([binary, "init"], cwd=checkout, check=True, capture_output=True)
    assert ignore.read_bytes() == custom
    trail("repo", "init", ID)
    trail("repo", "init", OTHER, code="repo_id_mismatch")
    declaration = checkout / ".trail/repo-id"
    declaration.write_bytes(ID.encode() + b"\r\n")
    file = checkout / PATH
    file.parent.mkdir()
    file.write_bytes(BYTES)
    g("add", "--", ".trail/repo-id", "docs")
    # Git trees carry raw bytes even on filesystems that reject such file names.
    sibling = g("hash-object", "-w", "--stdin", data=b"Unrelated sibling").strip()
    g("update-index", "-z", "--index-info", data=b"100644 " + sibling + b"\tdocs/other-\xff\0")
    g("commit", "-qm", "Pin the evidence and original identity")
    original = g("rev-parse", "HEAD").decode().strip()
    blob = g("rev-parse", "HEAD:" + PATH).decode().strip()
    raw = g("cat-file", "blob", blob)
    assert raw == BYTES

    request = {"actor": "custodian", "text": "Inspect original evidence", "path": PATH, "lines": [2, 3]}
    coord = json.loads(trail("brief", "source", "-", body=request))
    body = json.loads(trail("event", "get", coord["origin_store_id"], coord["object_ulid"],
                            "--rev", coord["revision_id"]))
    anchor, = body["annotations"]["core/anchors"]
    assert anchor == {"target": {"scheme": "git-path", "path": PATH, "repo": ID},
                      "at": {"object_format": fmt, "commit": original, "blob": blob, "lines": [2, 3]}}
    assert trail("brief", "open", "-", body=anchor) == b"old passage\r\nlast line"
    trail("brief", "source", "-", body={**request, "lines": [4, 4]}, code="invalid_line_range")
    trail("brief", "open", "-", body={**anchor, "at": {**anchor["at"], "blob": "0" * len(blob)}},
          code="pin_mismatch")
    trail("--repo-id", OTHER, "brief", "open", "-", body=anchor, code="repo_id_mismatch")
    foreign = {**anchor, "target": {**anchor["target"], "repo": OTHER}}
    trail("brief", "open", "-", body=foreign, code="repo_id_mismatch")
    trail("--binding", "unknown-ref", "--repo-id", ID, "brief", "open", "-", body=anchor,
          code="commit_unavailable")
    trail("brief", "open", "-", body=anchor, exe=root / "no-such-git", code="git_unavailable")
    if os.name == "posix":
        trail("brief", "open", "-", body=anchor, exe="/usr/bin/false", code="git_unsupported")
        trail("brief", "check", "--path", b"docs/bad-\xff", code="unsupported_path_encoding")
    for path in ("./" + PATH, "docs//file", "/absolute", "../outside"):
        trail("brief", "check", "--path", path, code="invalid_path")
    result([binary, "--store", store, "--git", git, "--repo", root, "brief", "open", "-"],
           json.dumps(anchor).encode(), "git_error")
    trail("event", "export", exe=root / "no-such-git")

    def check(selector, status, component=None, ty=None):
        report = json.loads(trail("--binding", original, "--at", selector, "brief", "check",
                                  "--coordinate", "-", body=coord))
        row, = report["evidence"]
        expected = {"status": status}
        if component is not None:
            expected.update(component=component, entry_type=ty)
        assert row["result"] == expected, (selector, row, expected)
        return row

    file.write_bytes(b"uncommitted")
    declaration.write_bytes(OTHER.encode())
    g("add", "--", PATH, ".trail/repo-id")
    check("HEAD", "file_unchanged")
    assert trail("brief", "open", "-", body=anchor) == b"old passage\r\nlast line"
    g("reset", "-q", "HEAD", "--", PATH, ".trail/repo-id")
    g("update-index", "--cacheinfo", "100755", blob, PATH)
    g("commit", "-qm", "Change the executable bit only")
    check("HEAD", "file_unchanged")
    # File status covers the whole blob, even when the pinned lines are unchanged.
    edited = g("hash-object", "-w", "--stdin", data=BYTES.replace(b"setup", b"new setup", 1))
    g("update-index", "--cacheinfo", "100755", edited.decode().strip(), PATH)
    g("commit", "-qm", "Edit only the uncited first line")
    check("HEAD", "file_changed")
    assert trail("--binding", original, "brief", "open", "-", body=anchor) == b"old passage\r\nlast line"
    g("add", "--", PATH)
    g("commit", "-qm", "Revise the cited evidence")
    selected = g("rev-parse", "HEAD").decode().strip()
    assert check(selected, "file_changed")["comparison_commit"] == selected
    # Both objects exist, but this commit does not bind the old blob at that path.
    shifted = {**anchor, "at": {**anchor["at"], "commit": selected}}
    trail("--binding", original, "brief", "open", "-", body=shifted, code="pin_mismatch")
    check("--not-a-revision", "commit_unavailable")
    assert check(blob, "commit_unavailable")["comparison_commit"] is None
    assert trail("--binding", original, "brief", "open", "-", body=anchor) == b"old passage\r\nlast line"

    # Build dedicated tree entries using plumbing. No symlink or submodule checkout is needed.
    def commit_tree(rows):
        tree = g("mktree", "-z", data=b"".join(mode + b" " + kind + b" " + oid.encode() +
                                                  b"\t" + name + b"\0" for mode, kind, oid, name in rows))
        return g("commit-tree", tree.strip().decode(), "-m", "Inspect tree entry").decode().strip()

    check(commit_tree([]), "path_missing")
    check(commit_tree([(b"100644", b"blob", blob, b"docs")]), "unsupported_entry_type", "docs", "file")
    for mode, kind, oid, ty in [(b"120000", b"blob", blob, "symlink"),
                                (b"160000", b"commit", original, "gitlink"),
                                (b"040000", b"tree", g("rev-parse", original + "^{tree}").decode().strip(), "tree")]:
        inner = g("mktree", "-z", data=mode + b" " + kind + b" " + oid.encode() +
                  b"\tA #1%25.md\0").decode().strip()
        check(commit_tree([(b"040000", b"tree", inner, b"docs")]),
              "unsupported_entry_type", "A #1%25.md", ty)

    mismatched = json.loads(json.dumps(body))
    at = mismatched["annotations"]["core/anchors"][0]["at"]
    width = 64 if fmt == "sha1" else 40
    at.update(object_format="sha256" if fmt == "sha1" else "sha1",
              commit="a" * width, blob="b" * width)
    mismatched["object"]["object_ulid"] = "00000000000000000000000001"
    other = json.loads(trail("event", "ingest", "-", body=mismatched))
    report = json.loads(trail("--binding", original, "--at", "no-such-commit", "brief",
                              "check", "--coordinate", "-", body=other))
    assert report["evidence"][0]["result"] == {"status": "object_format_mismatch"}
    assert report["evidence"][0]["comparison_commit"] is None

    # Remove only temporary witness objects; the binding's identity tree stays available.
    def without(oid, observe):
        loose = checkout / ".git" / "objects" / oid[:2] / oid[2:]
        saved = loose.read_bytes()
        # Windows requires clearing the read-only flag before removing a loose object.
        loose.chmod(0o600)
        loose.unlink()
        try:
            observe()
        finally:
            loose.write_bytes(saved)

    subtree = g("rev-parse", selected + ":docs").decode().strip()
    without(subtree, lambda: check(selected, "object_unavailable"))
    without(blob, lambda: trail("--binding", original, "brief", "open", "-", body=anchor,
                                code="object_unavailable"))
    declaration.write_bytes(ID.encode() + b"\n\n")
    g("add", "--", ".trail/repo-id")
    g("commit", "-qm", "Malformed repository declaration")
    trail("--repo-id", ID, "brief", "open", "-", body=anchor, code="invalid_repo_id")
    g("rm", "-q", "--", ".trail/repo-id")
    g("commit", "-qm", "Remove tracked identity")
    trail("brief", "open", "-", body=anchor, code="repo_id_missing")
    assert trail("--repo-id", ID, "brief", "open", "-", body=anchor) == b"old passage\r\nlast line"
    return anchor["at"]["object_format"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--git", required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    isolate_git(args.git)
    completed = []
    with TemporaryDirectory(prefix="trail-immutable-git-") as temp:
        for storage_format in ("sha1", "sha256"):
            completed.append(run(args.bin.resolve(), args.git, Path(temp), storage_format))
    finish("git_cases", completed, ("sha1", "sha256"))
    print("PASS immutable Git cases")
