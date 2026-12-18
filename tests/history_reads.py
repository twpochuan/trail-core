"""Compare selected event views against independent full replays."""
import argparse
import json
from pathlib import Path
import tempfile

from native_cases import finish
from store_exchange import canonical, coordinate, init, packet, response, revision
from wire_fixtures import ROOT, load_json


def correction():
    folder = ROOT / "fixtures/history-reads"
    expected = load_json(folder / "expected.json")
    ids = expected["revisions"]
    # Removing a target must not silently remove the checks for that citation.
    assert set(expected["A"]["incoming"]) == {"E1"}
    assert set(expected["B"]["incoming"]) == {"E1", "E2"}
    records = {}
    for cut, filename in (("A", "initial.json"), ("B", "correction.json")):
        envelope = load_json(folder / filename)
        events = envelope["events"]
        assert [e["revision_id"] for e in events] == sorted(ids[k] for k in expected[cut]["batch"])
        assert canonical(envelope) == canonical(packet(*(e["body"] for e in events)))
        records.update({e["revision_id"]: e["body"] for e in events})
    assert len(records) == len(ids) == 5
    return expected, {label: records[digest] for label, digest in ids.items()}


def deliver(store, bodies, inserted):
    result = response(store, "event", "import", "-", body=packet(*bodies))
    assert canonical(result) == canonical({"inserted": inserted}), result


def key(body):
    return body["object"]["origin_store_id"], body["object"]["object_ulid"]


def verify(store, records, labels, expected):
    full = packet(*sorted((records[name] for name in labels), key=revision))
    assert canonical(response(store, "event", "export")) == canonical(full)
    for item in sorted(set(map(key, records.values()))):
        heads = [coordinate(records[n]) for n in expected["heads"] if key(records[n]) == item]
        assert response(store, "event", "get", *item) == heads
    for name, body in records.items():
        args = ("event", "get", *key(body))
        if name in labels:
            assert store.run(*args, "--rev", revision(body)) == canonical(body) + b"\n"
        else:
            store.run(*args, "--rev", revision(body), error="revision_not_found")
    for target, sources in expected["incoming"].items():
        body = records[target]
        rows = response(store, "event", "incoming", *key(body), "--rev", revision(body))
        assert canonical(rows) == canonical([
            {"source": coordinate(records[s]), "verb": "cites", "to": coordinate(body), "current": True}
            for s in sources
        ])


def two_readers(binary, root):
    expected, records = correction()
    live = init(binary, root / "live")
    snapshots = {}
    labels = []
    for cut in ("A", "B"):
        batch = expected[cut]["batch"]
        new = [records[name] for name in batch]
        labels.extend(batch)
        deliver(live, new, len(new))
        deliver(live, new, 0)
        verify(live, records, labels, expected[cut])
        # Build an independent baseline without relying on the live export or its order.
        copy = init(binary, root / cut)
        deliver(copy, [records[name] for name in reversed(labels)], len(labels))
        copy.run("store", "rebuild")
        verify(copy, records, labels, expected[cut])
        snapshots[cut] = copy
    verify(snapshots["A"], records, expected["A"]["batch"], expected["A"])
    # Neither new revision sorts after the old maximum.
    ids = expected["revisions"]
    assert max(ids[n] for n in expected["B"]["batch"]) < max(ids[n] for n in expected["A"]["batch"])
    return "two_readers"


def intermediate_heads(binary, root):
    _, records = correction()
    start = {**records["E1"], "text": "Open"}
    closed = {**start, "text": "Closed", "parents": [revision(start)]}
    reopened = {**start, "parents": [revision(closed)]}
    unrelated = records["Q3"]
    histories = [
        ("left", [closed], closed, [reopened, unrelated]),
        ("right", [unrelated], start, [reopened, closed]),
    ]
    exports = []
    for name, first, middle, last in histories:
        store = init(binary, root / name)
        deliver(store, [start], 1)
        deliver(store, first, 1)
        assert response(store, "event", "get", *key(start)) == [coordinate(middle)]
        deliver(store, last, 2)
        deliver(store, last, 0)
        store.run("store", "rebuild")
        assert response(store, "event", "get", *key(start)) == [coordinate(reopened)]
        assert response(store, "event", "get", *key(start), "--rev", revision(closed)) == closed
        exports.append(store.run("event", "export"))
    assert exports[0] == exports[1]
    complete = packet(*sorted([start, closed, reopened, unrelated], key=revision))
    assert canonical(json.loads(exports[0])) == canonical(complete)
    return "intermediate_heads"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    with tempfile.TemporaryDirectory(prefix="trail-history-") as directory:
        binary = args.bin.resolve(strict=True)
        completed = []
        for exercise in (two_readers, intermediate_heads):
            completed.append(exercise(binary, Path(directory)))
    finish("history_reads", completed, ("two_readers", "intermediate_heads"))
    print("PASS fixed references, exact citations and distinct intermediate heads")
