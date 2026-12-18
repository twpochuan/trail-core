"""Generate one portable exchange case and replay it through three CLI stores."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import tempfile

from store_exchange import coordinate, fixture, init, packet, response
from wire_fixtures import ROOT, canonical, revision
from git_environment import isolate_git


def example():
    record = json.loads((ROOT / "fixtures/git-handoff/observation.json").read_bytes())
    pin = {"target": {"scheme": "git-path", "repo": record["repo_id"], "path": record["path"]},
           "at": {"object_format": "sha1", "commit": record["original_commit"],
                  "blob": record["original_blob"], "lines": record["lines"]}}
    source = fixture("S1")
    before = {**source, "annotations": {}, "text": "Waiting for the contract."}
    pinned = {**source, "parents": [revision(before)], "text": "Original contract.",
              "annotations": {"brief/alias": "notes", "core/anchors": [pin]}}
    after = {**pinned, "parents": [revision(pinned)], "annotations": {"brief/alias": "notes"}}
    target = coordinate(pinned)
    decision = {**fixture("D1"), "edges": [{"verb": "cites", "to": target}]}
    left = {**decision, "parents": [revision(decision)], "text": "Keep the old wording."}
    right = {**left, "text": "Adopt the new wording."}
    merge = {**decision, "parents": sorted([revision(left), revision(right)]),
             "annotations": {"example/choices": {"votes": [True, 1, None]}}}
    head = coordinate(merge)
    review = {**fixture("R1"), "edges": [{"verb": "contradicts", "to": head}]}
    citation = {"reporting_head": head, "evidence": target}
    comparison = record["comparison_commit"]
    evidence = {**citation, **pin, "comparison_commit": comparison, "result": {"status": "file_changed"}}
    objection = {"reporting_head": head, "coordinate": coordinate(review), "author": review["origin"],
                 "text": review["text"], **review["edges"][0]}
    citing = sorted([decision, left, right, merge], key=revision)
    all_events = [before, pinned, after, *citing, review]
    return {
        "git": {"repo_id": record["repo_id"], "binding": record["binding_commit"], "at": comparison},
        "packet": packet(*sorted(all_events, key=revision)),
        "batches": [[revision(b) for b in batch] for batch in
                    [(before, decision), (right, left), (review, merge), (after, pinned)]],
        "fork_heads": [coordinate(b) for b in sorted([left, right], key=revision)],
        "unresolved": [citation],
        "heads": [coordinate(after), head, coordinate(review)],
        "incoming": [{"source": coordinate(b), "current": b == merge, **b["edges"][0]} for b in citing],
        "alias": {"op": "lookup_alias", "key": "brief/alias", "value": "notes"},
        "matches": {"objects": [after["object"], review["object"]]},
        "brief": {"heads": [head], "reviews": [objection], "evidence": [evidence], "unresolved": []},
    }


def replay(binary, git, directory, case):
    first, second, third = [init(binary, directory / name) for name in ("A", "B", "C")]
    binding = case["git"]
    check = ["--git", git, "--repo", ROOT, "--repo-id", binding["repo_id"],
             "--binding", binding["binding"], "--at", binding["at"], "brief", "check"]
    row, = case["brief"]["evidence"]
    head, target = row["reporting_head"], row["evidence"]

    def heads(store, coord):
        return response(store, "event", "get", coord["origin_store_id"], coord["object_ulid"])

    def deliver(store, envelope, count):
        result = response(store, "event", "import", "-", body=envelope)
        assert canonical(result) == canonical({"inserted": count}), result

    def verify(store):
        assert canonical(response(store, "event", "export")) == canonical(case["packet"])
        for coord in case["heads"]:
            assert heads(store, coord) == [coord]
        incoming = response(store, "event", "incoming", target["origin_store_id"], target["object_ulid"],
                            "--rev", target["revision_id"])
        assert canonical(incoming) == canonical(case["incoming"])
        assert response(store, "alias", "lookup", "-", body=case["alias"]) == case["matches"]
        assert response(store, *check, "--coordinate", "-", body=head) == case["brief"]
        # Only the merged decision still cites the historical pin. The source head dropped it.
        assert response(store, *check, "--path", row["target"]["path"]) == case["brief"]

    expected = case["packet"]
    size = len(expected["events"])
    deliver(first, {**expected, "events": list(reversed(expected["events"]))}, size)
    forwarded = response(first, "event", "export")
    records = {event["revision_id"]: event for event in forwarded["events"]}
    for index, ids in enumerate(case["batches"]):
        batch = {**forwarded, "events": [records[r] for r in ids]}
        deliver(second, batch, len(ids))
        if index == 1:
            assert heads(second, head) == case["fork_heads"]
        if index == 2:
            # An earlier edition of this same source object cannot satisfy the citation.
            report = response(second, *check, "--coordinate", "-", body=head)
            assert report == {**case["brief"], "evidence": [], "unresolved": case["unresolved"]}
    forwarded = response(second, "event", "export")
    deliver(third, forwarded, size)
    deliver(third, forwarded, 0)
    rebuilds = []
    for store in (first, second, third):
        verify(store)
        rebuilds.append(response(store, "store", "rebuild"))
        verify(store)
    assert rebuilds == [{"code": "ok"}] * 3
    return "replay"


def late_review(binary, directory):
    """Use complete exports to distinguish finishing an old read from catching up."""
    full = json.loads((ROOT / "fixtures/git-handoff/events.json").read_bytes())
    source, review, decision = full["events"]
    assert [row["revision_id"][7:11] for row in full["events"]] == ["9758", "a562", "cefd"]
    assert review["body"]["edges"][0]["to"] == coordinate(decision["body"])
    earlier = {**full, "events": [source, decision]}
    sender = init(binary, directory / "sender")
    peer = init(binary, directory / "peer")

    def receive(store, records, count):
        result = response(store, "event", "import", "-", body={**full, "events": records})
        assert canonical(result) == canonical({"inserted": count}), result

    receive(sender, earlier["events"], 2)
    frozen = response(sender, "event", "export")
    assert frozen == earlier
    first, rest = frozen["events"][:1], frozen["events"][1:]
    receive(peer, first, 1)
    receive(sender, [review], 1)
    latest = response(sender, "event", "export")
    assert latest == full
    # Taking page two from the changed live order would substitute the review.
    assert first + latest["events"][1:2] == [source, review]
    receive(peer, first, 0)  # Resume by resending the last acknowledged page.
    receive(peer, rest, 1)
    assert response(peer, "event", "export") == earlier
    # Every digest at the new cut is at or below the old maximum.
    assert max(row["revision_id"] for row in latest["events"]) == decision["revision_id"]
    assert review not in frozen["events"]
    receive(peer, latest["events"], 1)
    peer.run("store", "rebuild")
    receive(peer, latest["events"], 0)
    assert response(peer, "event", "export") == full
    return "late_review"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--bin", type=Path)
    action.add_argument("--emit", action="store_true", help="Print the exchange vector without a CLI")
    parser.add_argument("--git", default=os.environ.get("TRAIL_GIT", "git"))
    args = parser.parse_args()
    if args.emit:
        print(json.dumps(example(), indent=2))
    else:
        if not __debug__:
            raise SystemExit("Python assertions are required")
        isolate_git(args.git)
        binary = args.bin.resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="trail-exchange-") as temp:
            completed = [
                replay(binary, args.git, Path(temp), example()),
                late_review(binary, Path(temp)),
            ]
            assert Counter(completed) == Counter(["replay", "late_review"]), completed
        print("PASS three-store exchange, late evidence, snapshot boundaries and index rebuild")
        if directory := os.environ.get("TRAIL_JUNIT_DIR"):
            from native_junit import write_junit
            write_junit(directory, "history", "tests.exchange_histories", completed)
