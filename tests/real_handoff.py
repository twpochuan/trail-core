"""Replay the retained Git handoff from a fresh receiving store."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from git_environment import isolate_git
from handoff_compare import assert_same

ROOT = Path(__file__).resolve().parents[1]


def run(argv, *, data=None):
    return subprocess.run(argv, input=data, stdout=subprocess.PIPE, check=True).stdout


def revision_args(coord):
    return [coord["origin_store_id"], coord["object_ulid"], "--rev", coord["revision_id"]]


def observed_handoff(trail, record, decision, git, reviewed):
    def exact(coord):
        return json.loads(trail("event", "get", *revision_args(coord)))

    body = exact(decision)
    report = json.loads(trail("brief", "check", "--coordinate", "-", obj=decision))
    assert report["heads"] == [decision] and report["unresolved"] == []
    reviews = [{"reporting_head": decision, "coordinate": record["review"],
                "author": record["author"], "verb": record["stance"], "to": decision,
                "text": exact(record["review"])["text"]}] if reviewed else []
    assert report["reviews"] == reviews
    row, = report["evidence"]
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
    assert row in reverse["evidence"] and reverse["reviews"] == reviews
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


def capture_older_adoption(trail, packet, saved, original):
    trail("event", "import", packet)
    decision = original["decision"]["coordinate"]
    successor = json.loads(trail("brief", "decide", "-", obj={
        "actor": "editor", "parent": decision, "cites": [], "text": "Drop the pin."}))
    # Adopt the original only after the successor is visible.
    request = {"op": "cas", "ref_key": "refs/adopted", "caller": "publisher",
               "request_id": "keep", "expected_generation": 0, "target": decision}
    trail("ref", "cas", "-", obj=request)
    saved.write_bytes(trail("event", "export"))
    adopted = json.loads(trail("ref", "get", request["ref_key"]))["target"]
    assert adopted == decision
    report = json.loads(trail("brief", "check", "--coordinate", "-", obj=adopted))
    assert report == {"heads": [successor], "reviews": [], "evidence": [], "unresolved": []}

    body = json.loads(trail("event", "get", *revision_args(adopted)))
    assert body == original["decision"]["body"]
    review, = original["report"]["reviews"]
    incoming, = json.loads(trail("event", "incoming", *revision_args(adopted)))
    assert incoming == {"source": review["coordinate"], "verb": review["verb"], "to": adopted,
                        "current": True}
    assert json.loads(trail("event", "get", *revision_args(incoming["source"])))["text"] == review["text"]
    citation, = body["edges"]
    passage, = original["passages"]
    assert citation == {"verb": "cites", "to": passage["evidence"]}
    source = json.loads(trail("event", "get", *revision_args(citation["to"])))
    pin, = source["annotations"]["core/anchors"]
    assert pin == {"target": passage["target"], "at": passage["at"]}
    assert trail("brief", "open", "-", obj=pin).hex() == passage["bytes_hex"]
    return {"decision": original["decision"], "report": report, "passages": []}


def adoption_and_disclosure(client, early, late, packet, decision, source):
    sender = client("sender")
    sender("event", "import", packet)
    amended = json.loads(sender("brief", "decide", "-", obj={
        "actor": "editor", "parent": decision, "cites": [source], "text": "Keep the original pin."}))
    history = json.loads(sender("event", "export"))
    # The same local request ID carries different approved coordinates at each authority.
    adoption = {"op": "cas", "ref_key": "refs/adopted", "caller": "publisher",
                "request_id": "approve", "expected_generation": 0}
    adopted = []
    for receiver, target in [(early, decision), (late, amended)]:
        receiver("event", "import", "-", obj=history)
        request = {**adoption, "target": target}
        receipt = json.loads(receiver("ref", "cas", "-", obj=request))
        assert receipt == {"code": "ok", "generation": 1, "target": target}
        adopted.append((receiver, request, receipt))

    # A sender can claim the publisher's name in both the revision and its endorsement.
    proposal = json.loads(sender("brief", "decide", "-", obj={
        "actor": "publisher", "parent": amended, "cites": [], "text": "Drop the pin."}))
    endorsement = json.loads(sender("brief", "review", "-", obj={
        "actor": "publisher", "stance": "verifies", "to": proposal, "text": "Approved."}))
    sender("ref", "cas", "-", obj={**adoption, "target": proposal})
    submission = json.loads(sender("event", "export"))
    for receiver, request, receipt in adopted:
        receiver("event", "import", "-", obj=submission)
        assert json.loads(receiver("event", "export")) == submission
        view = json.loads(receiver("brief", "check", "--coordinate", "-", obj=decision))
        assert view["heads"] == [proposal] and view["evidence"] == []
        review, = view["reviews"]
        assert review["coordinate"] == endorsement and review["to"] == proposal
        assert review["verb"] == "verifies" and review["author"]["actor_id"] == "publisher"
        current = json.loads(receiver("ref", "get", request["ref_key"]))
        assert current == receipt
        assert json.loads(receiver("ref", "cas", "-", obj=request)) == receipt
        trusted = json.loads(receiver("event", "get", *revision_args(current["target"])))
        assert trusted["edges"] == [{"verb": "cites", "to": source}]

    # A private store can point outward without writing a backlink to the public store.
    public = early("event", "export")
    private = client("private")
    note = json.loads(private("brief", "review", "-", obj={
        "actor": "private-reviewer", "stance": "contradicts", "to": decision,
        "text": "Synthetic restricted observation."}))
    body = json.loads(private("event", "get", *revision_args(note)))
    assert body["edges"] == [{"verb": "contradicts", "to": decision}]
    assert early("event", "export") == public
    print("PASS independent adoption, receipt replay and private reference isolation")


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

    def client(name):
        def trail(*words, obj=None):
            data = json.dumps(obj).encode() if obj is not None else None
            return run([args.bin, "--git", args.git, "--repo", repo, "--store", work / name,
                        "--repo-id", record["repo_id"], "--binding", binding,
                        "--at", record["comparison_commit"], *words], data=data)

        trail("init")
        return trail

    early, late = client("early"), client("late")
    early("event", "import", packet)
    complete = json.loads(packet.read_bytes())
    before = [e for e in complete["events"] if e["revision_id"] != record["review"]["revision_id"]]
    late("event", "import", "-", obj={**complete, "events": before})
    captures = []
    for receiver, reviewed in [(early, True), (late, False)]:
        saved = work / ("reviewed.json" if reviewed else "pending.json")
        saved.write_bytes(receiver("event", "export"))
        captures.append((saved, observed_handoff(receiver, record, decision, git, reviewed)))

    delivery = json.loads(late("event", "import", packet))
    assert delivery == {"inserted": 1}
    assert early("event", "export") == late("event", "export")
    assert json.loads(early("event", "export")) == complete
    # Both live stores now agree. Their earlier captures still differ.
    _, original = captures[0]
    saved = work / "older-adoption.json"
    captures.append((saved, capture_older_adoption(client("adopter"), packet, saved, original)))
    for saved, observed in captures:
        reconstructed = run([sys.executable, "-B", ROOT / "tools/read_handoff.py", "--packet", saved,
                             "--coordinate", shared, "--repo", repo, "--repo-id", record["repo_id"],
                             "--at", record["comparison_commit"], "--binding", binding, "--git", args.git])
        assert_same(observed, json.loads(reconstructed))
    print("PASS independent handoff replay, review visibility and exact evidence for older adoption")
    adoption_and_disclosure(client, early, late, packet, decision, record["source"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--git", default="git")
    parser.add_argument("--repo", type=Path, required=True, help="Real Git checkout or a local history bundle")
    parser.add_argument("--record", type=Path, default=ROOT / "fixtures/git-handoff")
    options = parser.parse_args()
    isolate_git(options.git)
    options.bin = options.bin.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="trail-real-handoff-") as temp:
        replay(options, Path(temp))
