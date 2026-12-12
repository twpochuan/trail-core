"""Generate one portable exchange case and replay it through three CLI stores."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from store_exchange import coordinate, fixture, init, packet, response
from wire_fixtures import ROOT, canonical, revision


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
        assert response(store, "event", "import", "-", body=envelope) == {"inserted": count}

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
    for store in (first, second, third):
        verify(store)
        store.run("store", "rebuild")
        verify(store)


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
        with tempfile.TemporaryDirectory(prefix="trail-exchange-") as temp:
            replay(args.bin.resolve(strict=True), args.git, Path(temp), example())
        print("PASS three-store exchange, late evidence, fork, merge and index rebuild")
