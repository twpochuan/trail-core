"""Verify an isolated recovery point and distinguish a bad lookup from lost history."""
import argparse
import json
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from native_cases import finish
from store_exchange import coordinate, fixture, packet, response
from wire_fixtures import Client, FIXTURES, ROOT, canonical, revision


def refuse_leaf_loss(client, path, dest):
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("DELETE FROM events WHERE revision_id=?", (revision(fixture("R2")),))
        db.commit()
        orphans = db.execute("PRAGMA foreign_key_check").fetchall()
        version = db.execute("PRAGMA user_version").fetchone()
        assert orphans
    for args in [("check",), ("rebuild",), ("backup", dest), ("restore", dest)]:
        client.run("store", *args, error="history_inconsistent")
        assert not (dest / "trail.sqlite3").exists()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == orphans
        assert db.execute("PRAGMA user_version").fetchone() == version


def exercise(binary, root, mode):
    live = Client(binary, root / "live")
    path = root / "live/trail.sqlite3"
    backup = root / "backup"
    restored = root / "restored"
    claim = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    key = claim["ref_key"]
    live.run("init", "--journal", mode)
    source, decision, old, new = (fixture(n) for n in ("S1", "D1", "R1", "R2"))
    response(live, "event", "import", "-", body=packet(source, decision, old))
    with closing(sqlite3.connect(path)) as reader:
        assert reader.execute("PRAGMA journal_mode").fetchone() == (mode,)
        if mode == "wal":
            reader.execute("BEGIN")
            assert reader.execute("SELECT count(*) FROM events").fetchone() == (3,)
        live.ingest(new)
        receipt = response(live, "ref", "cas", "-", body=claim)
        snapshot = response(live, "store", "check")
        assert snapshot == {"code": "ok", "events": 4, "refs": 1, "receipts": 1,
                            "store_id": reader.execute("SELECT store_id FROM authority").fetchone()[0]}
        assert response(live, "store", "backup", backup) == snapshot
        if mode == "wal":
            assert reader.execute("SELECT count(*) FROM events").fetchone() == (3,)

    # The original writer advances after the snapshot. Keep the copy isolated.
    clear = {**claim, "expected_generation": 1, "request_id": "after", "target": None}
    cleared = {"code": "ok", "generation": 2, "target": None}
    assert response(live, "ref", "cas", "-", body=clear) == cleared
    saved = Client(binary, backup)
    assert response(saved, "store", "restore", restored) == snapshot
    saved.run("store", "restore", restored, error="backup_exists")
    copy = Client(binary, restored)
    assert response(copy, "ref", "get", key) == receipt
    assert response(copy, "ref", "cas", "-", body=claim) == receipt
    assert response(copy, "store", "check") == snapshot
    assert live.run("event", "export") == copy.run("event", "export")
    obj = new["object"]
    args = ("event", "get", obj["origin_store_id"], obj["object_ulid"])
    assert copy.run(*args) == live.run(*args)
    lookup = {"op": "lookup_alias", "key": "brief/alias", "value": "notes"}
    aliases = response(live, "alias", "lookup", "-", body=lookup)
    with closing(sqlite3.connect(restored / "trail.sqlite3")) as db:
        db.executescript("DELETE FROM event_strings; DROP VIEW object_heads;")
    copy.run("store", "check", error="index_mismatch")
    assert response(copy, "store", "rebuild") == {"code": "ok"}
    assert live.run("event", "export") == copy.run("event", "export")
    assert copy.run(*args) == live.run(*args)
    assert response(copy, "alias", "lookup", "-", body=lookup) == aliases
    assert response(copy, "store", "check") == snapshot

    # Two copies can issue different receipts under the same three identifiers.
    query = dict(op="receipt", store_id=snapshot["store_id"], caller=clear["caller"],
                 request_id=clear["request_id"])
    assert response(copy, "ref", "receipt", "-", body=query)["receipt"] is None
    alternate = {**clear, "target": coordinate(new)}
    moved = {"code": "ok", "generation": 2, "target": coordinate(new)}
    assert response(copy, "ref", "cas", "-", body=alternate) == moved
    assert response(copy, "ref", "get", key) == moved
    assert response(live, "ref", "get", key) == cleared
    assert response(live, "ref", "receipt", "-", body=query)["receipt"] == {"intent": clear, "reply": cleared}
    assert response(copy, "ref", "receipt", "-", body=query)["receipt"] == {"intent": alternate, "reply": moved}
    for writer in (live, copy):
        assert response(writer, "store", "check") == {**snapshot, "receipts": 2}
        assert response(writer, "ref", "cas", "-", body=claim) == receipt

    with closing(sqlite3.connect(restored / "trail.sqlite3")) as db:
        if mode == "wal":
            db.execute("UPDATE events SET canonical=? WHERE revision_id=?", (b"{}", revision(old)))
        else:
            db.execute("DELETE FROM ref_receipts")
        db.commit()
    for command in ("check", "rebuild"):
        copy.run("store", command, error="damaged_history")
    copy.run("store", "backup", root / "invalid", error="damaged_history")
    assert not (root / "invalid/trail.sqlite3").exists()
    refuse_leaf_loss(live, path, root / "inconsistent")

    if mode == "delete":
        # Build an index in the wrong order without depending on the SQLite page layout.
        with closing(sqlite3.connect(backup / "trail.sqlite3")) as db:
            db.create_collation("NOCASE", lambda a, b: (b > a) - (b < a))
            db.execute("CREATE INDEX stale_lookup ON event_strings(source COLLATE NOCASE)")
        saved.run("store", "check", error="sqlite_integrity_error")
        return "delete"
    return "wal"


def legacy(binary, root):
    path = root / "trail.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.executescript((ROOT / "fixtures/wp-01.sql").read_text())
        authority, = db.execute("SELECT store_id FROM authority").fetchone()
        for name in ("R1", "R2"):
            body = fixture(name)
            obj = body["object"]
            db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",
                       (revision(body), obj["origin_store_id"], obj["object_ulid"], body["kind"],
                        int(name == "R1"), (FIXTURES / "valid" / f"{name}.jcs").read_bytes()))
        db.execute("INSERT INTO parents VALUES(?,?)", (revision(fixture("R2")), revision(fixture("R1"))))
        db.commit()
    client = Client(binary, root)
    original = path.read_bytes()
    query = canonical({"op": "receipt", "store_id": authority, "caller": "alex", "request_id": "A"})
    client.run("ref", "receipt", "-", data=query, error="unsupported_store_schema")
    assert path.read_bytes() == original
    snapshot = dict(code="ok", store_id=authority, events=2, refs=0, receipts=0)
    assert response(client, "store", "restore", root / "new") == snapshot
    restored = Client(binary, root / "new")
    assert response(restored, "store", "check") == snapshot
    for name in ("R1", "R2"):
        body = fixture(name)
        assert restored.read(body, revision(body)) == (FIXTURES / "valid" / f"{name}.jcs").read_bytes() + b"\n"
    head = fixture("R2")
    key = head["object"]
    assert response(restored, "event", "get", key["origin_store_id"], key["object_ulid"]) == [coordinate(head)]
    lookup = {"op": "lookup_alias", "key": "brief/alias", "value": "notes"}
    assert response(restored, "alias", "lookup", "-", body=lookup) == {"objects": [key]}
    assert path.read_bytes() == original
    refuse_leaf_loss(client, path, root / "legacy-loss")
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=99")
    original = path.read_bytes()
    client.run("store", "restore", root / "future", error="unsupported_store_schema")
    assert path.read_bytes() == original and not (root / "future/trail.sqlite3").exists()
    return "legacy"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    binary = parser.parse_args().bin.resolve(strict=True)
    if not __debug__:
        raise SystemExit("Python assertions are required")
    completed = []
    with TemporaryDirectory() as temp:
        for journal in ("wal", "delete"):
            completed.append(exercise(binary, Path(temp) / journal, journal))
        completed.append(legacy(binary, Path(temp)))
    finish("recovery", completed, ("wal", "delete", "legacy"))
    print("PASS verified snapshots, later receipts, repair and isolated legacy restore")
