"""Merge two Git contributions, then replay them without transferring adoption."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from brief_cases import Case, GUIDE, PASSAGE, REPO_ID, ROOT, at_coordinate, run, same_items
from git_environment import isolate_git
from native_cases import finish
from wire_fixtures import Client, canonical, revision


def proposals(case, commit, decision):
    """This experiment accepts one canonical file per child of the approved decision."""
    records = []
    key = {name: decision[name] for name in ("origin_store_id", "object_ulid")}
    tree = case.git("ls-tree", "-rz", "--full-tree", commit, "--", "proposals")
    for entry in tree.rstrip(b"\0").split(b"\0"):
        metadata, path = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        if (mode, kind) != (b"100644", b"blob"):
            raise ValueError("Expected a regular proposal file")
        raw = case.git("cat-file", "blob", oid.decode("ascii"))
        body = json.loads(raw)
        digest = revision(body)
        expected = "proposals/" + digest.removeprefix("sha256:") + ".json"
        if raw != canonical(body) + b"\n" or path != expected.encode():
            raise ValueError("Proposal bytes or filename disagree with the event digest")
        if (body["kind"] != "brief/decision" or body["object"] != key
                or body["parents"] != [decision["revision_id"]]):
            raise ValueError("Proposal outside the permitted decision and parent")
        records.append({"revision_id": digest, "body": body})
    return {"format": "trail-core/packet/1", "events": records}


def submit(case, branch, base, decision, cites):
    case.git("switch", "-qc", branch, case.first)
    store = case.root / branch
    case.cli("init", store=store)
    case.cli("event", "import", base, store=store)
    request = {"actor": branch, "text": f"Proposal from {branch}", "parent": decision, "cites": cites}
    child = case.command("brief", "decide", "-", body=request, store=store)
    folder = case.repo / "proposals"
    folder.mkdir(exist_ok=True)
    path = folder / (child["revision_id"].removeprefix("sha256:") + ".json")
    path.write_bytes(case.cli("event", "get", *at_coordinate(child), store=store))
    if not cites:
        (case.repo / GUIDE).write_bytes(b"Replace the previously approved procedure.\n")
    return child, case.commit(f"Submit {branch} interpretation")


def receive(case, name, base, decision, review, deliveries):
    store = case.root / name
    case.cli("init", store=store)
    case.cli("event", "import", base, store=store)
    request = {"op": "cas", "ref_key": "refs/adopted", "expected_generation": 0,
               "request_id": "base", "caller": "custodian", "target": decision}
    receipt = case.command("ref", "cas", "-", body=request, store=store)
    for packet in deliveries:
        case.cli("event", "import", "-", body=packet, store=store)
    assert case.command("ref", "get", request["ref_key"], store=store) == receipt
    assert receipt["target"] == decision
    assert case.command("event", "incoming", *at_coordinate(decision), store=store) == [
        {"source": review, "verb": "verifies", "to": decision, "current": True}]
    return case.cli("event", "export", store=store), case.inspect(decision, store=store)


def independent(case, packet, coordinate, report):
    shared = case.root / "coordinate.json"
    shared.write_bytes(canonical(coordinate))
    view = json.loads(run([
        sys.executable, "-B", ROOT / "tools/read_handoff.py", "--packet", packet,
        "--coordinate", shared, "--repo", case.repo, "--repo-id", REPO_ID,
        "--binding", case.last, "--at", case.last, "--git", case.git_exe]))
    assert view["report"] == report
    assert view["decision"]["coordinate"] == coordinate
    assert revision(view["decision"]["body"]) == coordinate["revision_id"]
    passage, = view["passages"]
    assert passage["reporting_head"] == report["evidence"][0]["reporting_head"]
    return passage


def exchange(case):
    case.git("config", "gc.auto", "0")
    source = case.create("source", "alex", "Original passage", path=GUIDE, lines=[2, 3])
    decision = case.create("decide", "alex", "Use the procedure", cites=[source])
    review = case.create("review", "blair", "Verified this version", stance="verifies", to=decision)
    base = case.root / "base.json"
    base.write_bytes(case.cli("event", "export"))

    keep, left = submit(case, "keep", base, decision, [source])
    drop, right = submit(case, "drop", base, decision, [])
    case.git("merge", "--no-ff", "-qm", "Combine independent proposals", left)
    case.last = case.git("rev-parse", "HEAD").decode().strip()
    assert case.git("rev-list", "-1", "--parents", "HEAD").decode().split() == [case.last, right, left]
    a, b, both = (proposals(case, commit, decision) for commit in (left, right, case.last))
    combined = receive(case, "merged", base, decision, review, [both])
    assert receive(case, "forward", base, decision, review, [a, b]) == combined
    assert receive(case, "reverse", base, decision, review, [b, a]) == combined
    exported, report = combined
    same_items(report["heads"], [keep, drop])
    assert report["reviews"] == [] and report["unresolved"] == []
    row, = report["evidence"]
    assert row["reporting_head"] == keep and row["evidence"] == source
    assert row["result"] == {"status": "file_changed"}
    candidate = case.root / "candidate.json"
    candidate.write_bytes(exported)
    for child in (keep, drop):
        assert independent(case, candidate, child, report)["bytes_hex"] == PASSAGE.hex()

    # Replay the trusted packet against the merged Git tree, even when a proposal drops the pin.
    _, trusted = receive(case, "trusted", base, decision, review, [])
    alert, = trusted["evidence"]
    assert alert["reporting_head"] == decision and alert["result"] == {"status": "file_changed"}
    assert trusted["reviews"][0]["coordinate"] == review
    assert independent(case, base, decision, trusted)["bytes_hex"] == PASSAGE.hex()
    anchor = {"target": alert["target"], "at": alert["at"]}
    assert case.cli("brief", "open", "-", body=anchor) == PASSAGE

    # Withhold only the original loose blob in the disposable repository.
    oid = anchor["at"]["blob"]
    loose = case.repo / ".git" / "objects" / oid[:2] / oid[2:]
    loose.chmod(0o600)
    loose.rename(case.root / "withheld")
    assert independent(case, base, decision, trusted)["error"] == "object_unavailable"
    assert independent(case, candidate, keep, report)["error"] == "object_unavailable"
    Client(case.binary, case.store).run("--git", case.git_exe, "--repo", case.repo,
                                       "brief", "open", "-", data=canonical(anchor), error="object_unavailable")
    return "competing_proposals"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", required=True, type=Path)
    parser.add_argument("--git", default=os.environ.get("TRAIL_GIT", "git"))
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    isolate_git(args.git)
    with tempfile.TemporaryDirectory(prefix="trail-exchange-") as directory:
        completed = exchange(Case(Path(directory), args.bin.resolve(strict=True), args.git))
    finish("git_exchange", [completed], ("competing_proposals",))
    print("PASS clean Git merge, competing revisions, retained adoption and unavailable passage")
