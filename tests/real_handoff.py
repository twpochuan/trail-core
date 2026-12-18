"""Replay the retained Git handoff from a fresh receiving store."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from git_environment import isolate_git
from handoff_compare import assert_same
from native_cases import finish
from replay_handoff import revision_args, run

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RECORD = ROOT / "fixtures/git-handoff"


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


def capture_older_adoption(trail, packet, decision):
    trail("event", "import", packet)
    successor = json.loads(trail("brief", "decide", "-", obj={
        "actor": "editor", "parent": decision, "cites": [], "text": "Drop the pin."}))
    # Adopt the original only after the successor is visible.
    request = {"op": "cas", "ref_key": "refs/adopted", "caller": "publisher",
               "request_id": "keep", "expected_generation": 0, "target": decision}
    receipt = json.loads(trail("ref", "cas", "-", obj=request))
    state = json.loads(trail("ref", "get", request["ref_key"]))
    assert state == receipt == {"code": "ok", "generation": 1, "target": decision}
    # Application evidence stays private and outside the exported event history.
    return {"authority": json.loads(trail("store", "check"))["store_id"],
            "scope": "Full synthetic handoff", "policy": "retain-approved/1",
            "approved": decision, "request": request, "receipt": receipt,
            "ref": state, "head": successor}


def check_older_adoption(trail, folder, audit, original):
    trail("event", "import", folder / "events.json")
    saved = json.loads(audit.read_bytes())
    assert saved["inputs"] == json.loads((folder / "observed.json").read_bytes())["inputs"]
    assert saved["policy"] == "retain-approved/1" and saved["scope"] == "Full synthetic handoff"
    assert saved["authority"] != json.loads(trail("store", "check"))["store_id"]
    request = saved["request"]
    assert json.loads(trail("ref", "get", request["ref_key"])) == {
        "code": "ok", "generation": 0, "target": None}
    assert saved["receipt"] == saved["ref"]
    adopted = saved["ref"]["target"]
    assert adopted == request["target"] == saved["approved"] == original["decision"]["coordinate"]
    report = json.loads(trail("brief", "check", "--coordinate", "-", obj=adopted))
    assert report == {"heads": [saved["head"]], "reviews": [], "evidence": [], "unresolved": []}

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
    return "older_adoption"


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
    pin, = json.loads(sender("event", "get", *revision_args(source)))["annotations"]["core/anchors"]
    passage = sender("brief", "open", "-", obj=pin)
    for receiver, request, receipt in adopted:
        receiver("event", "import", "-", obj=submission)
        assert json.loads(receiver("event", "import", "-", obj=submission)) == {"inserted": 0}
        receiver("store", "rebuild")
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
        assert receiver("brief", "open", "-", obj=pin) == passage

    def public_view():
        return (early("event", "export"), early("ref", "get", adoption["ref_key"]),
                early("event", "incoming", *revision_args(decision)),
                early("brief", "check", "--coordinate", "-", obj=decision))

    public = public_view()
    private = client("private")
    for target in (decision, proposal):
        note = json.loads(private("brief", "review", "-", obj={
            "actor": "private-reviewer", "stance": "contradicts", "to": target,
            "text": "Synthetic restricted observation."}))
        body = json.loads(private("event", "get", *revision_args(note)))
        assert body["edges"] == [{"verb": "contradicts", "to": target}]
        assert public_view() == public
    return "authority_isolation"


def replay(args, work):
    record = json.loads((args.record / "observation.json").read_bytes())
    shared = args.record / "decision.json"
    packet = args.record / "events.json"
    decision = json.loads(shared.read_bytes())
    binding = record.get("binding_commit", record["comparison_commit"])
    repo = args.repo
    git_command = [args.git, "--no-lazy-fetch", "--no-replace-objects"]
    if repo.is_file():
        restored = work / "history.git"
        run([*git_command, "clone", "--quiet", "--bare", str(repo), str(restored)])
        repo = restored

    def git(*words):
        return run([*git_command, "--literal-pathspecs", "-C", repo, *words])

    stores = work / "live"

    def client(name):
        def trail(*words, obj=None):
            data = json.dumps(obj).encode() if obj is not None else None
            return run([args.bin, "--git", args.git, "--repo", repo, "--store", stores / name,
                        "--repo-id", record["repo_id"], "--binding", binding,
                        "--at", record["comparison_commit"], *words], data=data)

        trail("init")
        return trail

    early, late = client("early"), client("late")
    early("event", "import", packet)
    complete = json.loads(packet.read_bytes())
    before = [e for e in complete["events"] if e["revision_id"] != record["review"]["revision_id"]]
    late("event", "import", "-", obj={**complete, "events": before})

    def replay_command(folder, action, repository=repo, filename="observed.json"):
        return [sys.executable, "-B", ROOT / "tests/replay_handoff.py", "--bin", args.bin,
                "--repo", repository, "--git", args.git, "--record", folder,
                action, folder / filename]

    def capture(name, receiver):
        folder = work / name
        folder.mkdir()
        (folder / "events.json").write_bytes(receiver("event", "export"))
        (folder / "decision.json").write_bytes(shared.read_bytes())
        inputs = {"repo_id": record["repo_id"], "binding_commit": binding,
                  "comparison_commit": record["comparison_commit"]}
        (folder / "observation.json").write_text(json.dumps(inputs), encoding="utf-8")
        run(replay_command(folder, "--save"))
        return json.loads((folder / "observed.json").read_bytes())

    for receiver, reviewed in [(early, True), (late, False)]:
        observed = capture("reviewed" if reviewed else "pending", receiver)["observed"]
        assert_same(observed_handoff(receiver, record, decision, git, reviewed), observed)

    delivery = json.loads(late("event", "import", packet))
    assert delivery == {"inserted": 1}
    assert early("event", "export") == late("event", "export")
    assert json.loads(early("event", "export")) == complete
    audit = work / "private-adoption.json"
    adopter = client("adopter")
    adoption = capture_older_adoption(adopter, packet, decision)
    older = capture("older", adopter)
    audit.write_text(json.dumps({**adoption, "inputs": older["inputs"]}), encoding="utf-8")
    isolation = adoption_and_disclosure(client, early, late, packet, decision, record["source"])

    # The two live receivers converged. Their distinct earlier reports must still replay.
    stores.rename(work / "offline")
    for folder in ("reviewed", "pending", "older"):
        run(replay_command(work / folder, "--verify"))
    original = json.loads((work / "reviewed/observed.json").read_bytes())["observed"]
    assert older["observed"]["decision"] == original["decision"] and not older["observed"]["passages"]
    older_adoption = check_older_adoption(client("fresh"), work / "older", audit, original)
    missing = work / "empty.git"
    run([*git_command, "init", "--bare", "-q", missing])
    failed = subprocess.run(replay_command(work / "reviewed", "--verify", missing), capture_output=True)
    assert failed.returncode and b"commit_unavailable" in failed.stderr, failed
    # With a valid binding and no current pins, still require the comparison commit.
    unbound = work / "older" / "observation.json"
    inputs = json.loads(unbound.read_bytes())
    inputs["comparison_commit"] = "0" * len(inputs["comparison_commit"])
    unbound.write_text(json.dumps(inputs), encoding="utf-8")
    failed = subprocess.run(replay_command(work / "older", "--save", filename="missing.json"),
                            capture_output=True)
    assert failed.returncode and b"commit_unavailable comparing" in failed.stderr, failed
    assert not (work / "older" / "missing.json").exists()
    # Agreement between today's two readers cannot replace the saved observation.
    reviewed = work / "reviewed"
    altered = json.loads((reviewed / "observed.json").read_bytes())
    altered["observed"]["report"]["reviews"] = []
    (reviewed / "altered.json").write_text(json.dumps(altered), encoding="utf-8")
    failed = subprocess.run(replay_command(reviewed, "--verify", filename="altered.json"),
                            capture_output=True)
    assert failed.returncode and not failed.stdout
    assert failed.stderr.strip() == b"Cannot replay handoff: Handoff differs at reviews"
    # A last-key-wins parser would hide the conflicting empty review list.
    saved = (reviewed / "observed.json").read_bytes()
    duplicate = saved.replace(b'"reviews":', b'"reviews": [], "reviews":', 1)
    (reviewed / "duplicate.json").write_bytes(duplicate)
    failed = subprocess.run(replay_command(reviewed, "--verify", filename="duplicate.json"),
                            capture_output=True)
    assert failed.returncode and not failed.stdout
    assert failed.stderr.strip() == b"Cannot replay handoff: Duplicate JSON member in observation"
    return isolation, older_adoption, "handoff_replay"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--git", default="git")
    parser.add_argument("--repo", type=Path, required=True, help="Real Git checkout or a local history bundle")
    parser.add_argument("--record", type=Path, default=DEFAULT_RECORD)
    options = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    # A parent started with -E can ignore optimization that its child readers would inherit.
    os.environ.pop("PYTHONOPTIMIZE", None)
    isolate_git(options.git)
    options.bin = options.bin.resolve(strict=True)
    options.repo = options.repo.resolve(strict=True)
    options.record = options.record.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="trail-real-handoff-") as temp:
        completed = replay(options, Path(temp))
    assert completed is not None, "Handoff replay did not finish"
    finish("real_handoff", completed, ("authority_isolation", "older_adoption", "handoff_replay"),
           report=options.repo == ROOT and options.record == DEFAULT_RECORD)
    print("PASS independent adoption, receipt replay and private reference isolation")
    print("PASS offline handoff replay, review visibility, older adoption and missing Git history")
