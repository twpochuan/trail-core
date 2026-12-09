"""Replay the retained Git handoff from a fresh receiving store."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from handoff_compare import assert_same

ROOT = Path(__file__).resolve().parents[1]


def run(argv, *, data=None):
    return subprocess.run(argv, input=data, stdout=subprocess.PIPE, check=True).stdout


def revision_args(coord):
    return [coord["origin_store_id"], coord["object_ulid"], "--rev", coord["revision_id"]]


def observed_handoff(trail, record, decision, git):
    def exact(coord):
        return json.loads(trail("event", "get", *revision_args(coord)))

    body = exact(decision)
    report = json.loads(trail("brief", "check", "--coordinate", "-", obj=decision))
    assert report["heads"] == [decision] and report["unresolved"] == []
    assert len(report["reviews"]) == len(report["evidence"]) == 1
    review = report["reviews"][0]
    assert review == {"reporting_head": decision, "coordinate": record["review"],
                      "author": record["author"], "verb": record["stance"], "to": decision,
                      "text": exact(record["review"])["text"]}
    row = report["evidence"][0]
    source = record["source"]
    assert row["reporting_head"] == decision and row["evidence"] == source
    assert row["result"] == {"status": "file_changed"}
    assert row["comparison_commit"] == record["comparison_commit"]
    assert {"verb": "cites", "to": source} in body["edges"]

    def blob_at(commit):
        raw = git("ls-tree", "-z", "--full-tree", commit, "--", record["path"])
        meta, name = raw.rstrip(b"\0").split(b"\t", 1)
        mode, typ, oid = meta.split()
        assert name == record["path"].encode() and mode in (b"100644", b"100755") and typ == b"blob"
        return oid.decode("ascii")

    original = blob_at(record["original_commit"])
    current = blob_at(record["comparison_commit"])
    assert original == record["original_blob"] and current != original
    if "comparison_blob" in record:
        assert current == record["comparison_blob"]
    original_bytes = git("cat-file", "blob", original)
    assert git("cat-file", "blob", current) != original_bytes
    at = {"object_format": git("rev-parse", "--show-object-format=storage").decode().strip(),
          "commit": record["original_commit"], "blob": original, "lines": record["lines"]}
    target = {"scheme": "git-path", "repo": record["repo_id"], "path": record["path"]}
    anchor = {"target": target, "at": at}
    assert row["at"] == at and row["target"] == target
    assert anchor in exact(source)["annotations"]["core/anchors"]
    reverse = json.loads(trail("brief", "check", "--path", record["path"]))
    assert row in reverse["evidence"] and review in reverse["reviews"]
    passage = trail("brief", "open", "-", obj=anchor)
    assert passage.hex() == record["passage_hex"]
    pieces = original_bytes.split(b"\n")
    lines = [x + b"\n" for x in pieces[:-1]]
    if pieces[-1]:
        lines.append(pieces[-1])
    first, last = record["lines"]
    assert 1 <= first <= last <= len(lines) and passage == b"".join(lines[first - 1:last])
    return {"decision": {"coordinate": decision, "body": body}, "report": report, "passages": [
        {"reporting_head": decision, "evidence": source, **anchor, "bytes_hex": passage.hex()}]}


def replay(args, work):
    record = json.loads((args.record / "observation.json").read_bytes())
    shared = args.record / "decision.json"
    packet = args.record / "events.json"
    decision = json.loads(shared.read_bytes())
    binding = record.get("binding_commit", record["comparison_commit"])
    repo = args.repo.resolve(strict=True)
    git_command = [args.git, "--no-lazy-fetch", "--no-replace-objects"]
    if repo.is_file():
        restored = work / "history.git"
        run([*git_command, "clone", "--quiet", "--bare", str(repo), str(restored)])
        repo = restored

    def git(*words):
        return run([*git_command, "--literal-pathspecs", "-C", repo, *words])

    def trail(*words, obj=None):
        data = json.dumps(obj).encode() if obj is not None else None
        return run([args.bin, "--git", args.git, "--repo", repo, "--store", work / "receiver",
                    "--repo-id", record["repo_id"], "--binding", binding,
                    "--at", record["comparison_commit"], *words], data=data)

    trail("init")
    trail("event", "import", packet)
    assert json.loads(trail("event", "export")) == json.loads(packet.read_bytes())
    observed = observed_handoff(trail, record, decision, git)
    print("PASS real handoff", flush=True)
    reconstructed = run([sys.executable, "-B", ROOT / "tools/read_handoff.py", "--packet", packet,
                         "--coordinate", shared, "--repo", repo, "--repo-id", record["repo_id"],
                         "--at", record["comparison_commit"], "--binding", binding, "--git", args.git])
    assert_same(observed, json.loads(reconstructed))
    print("PASS independent real readback")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--git", default="git")
    parser.add_argument("--repo", type=Path, required=True, help="Real Git checkout or a local history bundle")
    parser.add_argument("--record", type=Path, default=ROOT / "fixtures/git-handoff")
    options = parser.parse_args()
    options.bin = options.bin.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="trail-real-handoff-") as temp:
        replay(options, Path(temp))
