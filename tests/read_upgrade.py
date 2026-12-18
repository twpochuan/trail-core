"""Run the local upgrade rehearsal with distinct builds from the compatibility matrix."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile

from event_changes import changes
from event_pages import capture, expected, page, request, traverse
from history_reads import correction, deliver
from store_exchange import accept, canonical, coordinate, fixture, packet, response, revision
from wire_fixtures import Client, FIXTURES, load_json


def legacy(args, root):
    archive = root / "wp01"
    old = Client(args.wp01, archive)
    old.run("init")
    decision, source = fixture("D1"), fixture("S1")
    old.ingest(decision)
    path = archive / "trail.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (0,)
        authority, = db.execute("SELECT store_id FROM authority").fetchone()
    original = path.read_bytes()
    snapshot = Client(args.bin, archive)
    query = dict(op="receipt", store_id=authority, caller="alex", request_id="A")
    assert not snapshot.run("ref", "receipt", "-", data=canonical(query), error="unsupported_store_schema")
    assert path.read_bytes() == original

    upgraded = root / "isolated"
    report = response(snapshot, "store", "restore", upgraded)
    assert report == dict(code="ok", store_id=authority, events=1, refs=0, receipts=0)
    current = Client(args.bin, upgraded)
    obsolete = Client(args.wp01, upgraded)
    before = capture(current, 1)
    for reader in (old, obsolete, current):
        assert reader.read(decision, revision(decision)) == canonical(decision) + b"\n"
    assert response(current, "ref", "receipt", "-", body=query)["receipt"] is None

    # Negative control only. WP-01 can still write a migrated copy, but it
    # does not maintain the alias index. Keep it away from live writers.
    obsolete.ingest(source)
    lookup = dict(op="lookup_alias", key="brief/alias", value="notes")
    assert response(current, "alias", "lookup", "-", body=lookup) == {"objects": []}
    assert not current.run("store", "check", error="index_mismatch")
    current.run("store", "rebuild")
    assert response(current, "store", "check") == {**report, "events": 2}
    assert response(current, "alias", "lookup", "-", body=lookup) == {"objects": [source["object"]]}
    assert traverse(current, request(before)) == expected([decision])
    assert traverse(current, request(capture(current, 2))) == expected([decision], [source])
    for body in (source, decision):
        key = body["object"]
        assert response(current, "event", "get", key["origin_store_id"], key["object_ulid"]) == [coordinate(body)]
        assert current.read(body, revision(body)) == canonical(body) + b"\n"
    assert path.read_bytes() == original


def rehearse(args, root, mode):
    place = root / mode
    old, fixed, delta, now = (Client(exe, place) for exe in (args.before, args.fixed, args.delta, args.bin))
    old.run("init", "--journal", mode)
    with closing(sqlite3.connect(place / "trail.sqlite3")) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == (mode,)
    _, r = correction()
    first = [r["E1"], r["Q1"], r["Q2"], fixture("D1")]
    second = [r["Q3"], r["E2"]]
    deliver(old, first, 4)
    claim = load_json(FIXTURES / "cas/claim.json")
    reply = accept(old, claim, 1)
    authority = response(old, "store", "check")["store_id"]
    query = dict(op="receipt", store_id=authority, caller=claim["caller"], request_id=claim["request_id"])
    old.run("event", "cut", error="invalid_arguments")

    a = capture(fixed, 4)
    start = request(a, {"kind": "example/question"})
    questions = [item for item in expected(first) if item["body"]["kind"] == "example/question"]
    initial = page(fixed, start)
    cursor = initial["next"]
    assert cursor and initial["items"] == questions[:1]
    deliver(old, second, 2)
    b = capture(delta, 6)
    page(fixed, changes(a, b), "invalid_request")
    delta.run("ref", "receipt", "-", data=canonical(query), error="invalid_arguments")
    part = page(delta, changes(a, b))
    assert part["next"] and part["items"] == expected(second)[:1]

    # No ref-only operation should move the event cut. The accepted
    # receipt and the ref itself answer different questions.
    clear = {**claim, "request_id": "B", "expected_generation": 1, "target": None}
    cleared = accept(now, clear, 2)
    assert page(now, changes(a, b)) == part
    assert capture(now, 6) == b
    assert response(old, "ref", "get", claim["ref_key"]) == cleared
    assert response(now, "ref", "receipt", "-", body=query)["receipt"] == {"intent": claim, "reply": reply}
    assert accept(old, claim, 1) == reply
    assert response(now, "ref", "get", claim["ref_key"]) == cleared

    later = {**r["E2"], "parents": [revision(r["E2"])], "text": "One more update"}
    old.ingest(later)
    old.run("store", "rebuild")
    copy = root / f"old-backup-{mode}"
    old.run("store", "backup", copy)
    # Packet members may be serialized in a different order by another
    # build. Array order, revision IDs and exact event bytes must survive.
    bodies = sorted(first + second + [later], key=revision)
    full = canonical(packet(*bodies))
    assert canonical(response(old, "event", "export")) == full
    c = capture(now, 7)
    for reader in (now, Client(args.bin, copy)):
        assert response(reader, "store", "check") == dict(
            code="ok", store_id=authority, events=7, refs=1, receipts=2)
        reader.run("store", "rebuild")
        assert traverse(reader, {**start, "after": cursor}) == questions[1:]
        assert traverse(reader, changes(a, b, after=part["next"])) == expected(second)[1:]
        assert capture(reader, 7) == c
        assert traverse(reader, changes(b, c)) == expected([later])
        assert canonical(response(reader, "event", "export")) == full
        for body in bodies:
            assert reader.read(body, revision(body)) == canonical(body) + b"\n"
        assert response(reader, "ref", "get", claim["ref_key"]) == cleared
        for intent, result in ((claim, reply), (clear, cleared)):
            lookup = {**query, "request_id": intent["request_id"]}
            receipt = response(reader, "ref", "receipt", "-", body=lookup)["receipt"]
            assert canonical(receipt) == canonical({"intent": intent, "reply": result})
    assert capture(fixed, 7) == c
    assert traverse(delta, changes(b, c)) == expected([later])
    assert canonical(response(old, "event", "export")) == full


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("wp01", "before", "fixed", "delta", "bin"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(strict=True), required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    with tempfile.TemporaryDirectory(prefix="trail-upgrade-") as directory:
        legacy(args, Path(directory))
        print("PASS isolated WP-01 migration, stale lookup after obsolete write and verified rebuild")
        for journal in ("wal", "delete"):
            rehearse(args, Path(directory), journal)
            print(f"PASS {journal} cross-version writes, saved positions, old backup and local receipts")
