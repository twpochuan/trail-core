"""Interrupt real CLI processes in disposable stores on Linux or macOS."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import resource
import signal
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time

from store_exchange import coordinate, fixture, init, packet, response
from native_cases import finish
from wire_fixtures import Client, FIXTURES, ROOT, canonical, revision


def interrupt(command, writing):
    """Stop only the child, once its SQLite journal or snapshot contains bytes."""
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as worker:
        try:
            deadline = time.monotonic() + 10
            while worker.poll() is None and time.monotonic() < deadline:
                if writing():
                    worker.kill()
                    assert worker.wait() == -signal.SIGKILL
                    return
                time.sleep(0.002)
            raise AssertionError((command, worker.poll(), "missed the write boundary"))
        finally:
            if worker.poll() is None:
                worker.kill()


def during_write(client, path, *words):
    # Hold a shared rollback-journal lock. A writer can journal its changes but
    # cannot commit while the reader is active. No product fault hook is needed.
    journal = path.with_suffix(".sqlite3-journal")
    with closing(sqlite3.connect(path)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM events").fetchone()
        assert not journal.exists()
        interrupt([*client.command, *words], lambda: journal.exists() and journal.stat().st_size > 0)


def interrupt_wal(client, path, words):
    # Start with an empty WAL. Allow one complete frame and terminate this
    # writer on the next write. Each tested operation touches multiple pages.
    with closing(sqlite3.connect(path)) as reader:
        assert reader.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert reader.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM events").fetchone()
        page, = reader.execute("PRAGMA page_size").fetchone()
        limit = 32 + 24 + page  # WAL header, frame header, page data

        def one_frame():
            signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

        result = subprocess.run([*client.command, *words], capture_output=True, preexec_fn=one_frame)
        assert result.returncode == -signal.SIGXFSZ and not result.stdout, result
        wal = path.with_suffix(".sqlite3-wal").read_bytes()
        # Frame header bytes 4..7 contain the database size only on commit.
        assert len(wal) == limit and wal[36:40] == bytes(4), words


def wal_retries(binary, root):
    client = init(binary, root)
    path = root / "trail.sqlite3"
    source, decision, old, new = (fixture(n) for n in ("S1", "D1", "R1", "R2"))
    batch = root / "packet.json"
    batch.write_bytes(canonical(packet(source, new, decision, old)))
    claim = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    receipt = {"code": "ok", "generation": 1, "target": coordinate(decision)}

    def rows(reader):
        return [reader.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
                for table in ("events", "object_heads", "refs", "ref_receipts")]

    for words, events, reply in [
        (("event", "ingest", FIXTURES / "valid/S1.json"), [source], coordinate(source)),
        (("event", "import", batch), [source, decision, old, new], {"inserted": 0}),
        (("ref", "cas", FIXTURES / "cas/claim.json"), [source, decision, old, new], receipt),
    ]:
        with closing(sqlite3.connect(path)) as reader:
            before = rows(reader)
        interrupt_wal(client, path, words)
        with closing(sqlite3.connect(path)) as reader:
            reader.execute("BEGIN")
            assert rows(reader) == before
            # A separate, successful command whose caller loses the reply.
            subprocess.run([*client.command, *words], stdout=subprocess.DEVNULL, check=True)
            assert rows(reader) == before
        assert response(client, "event", "export") == packet(*sorted(events, key=revision))
        published = words[0] == "ref"
        current = receipt if published else {"code": "ok", "generation": 0, "target": None}
        assert response(client, "ref", "get", claim["ref_key"]) == current
        with closing(sqlite3.connect(path)) as reader:
            after = rows(reader)
            assert {row[0] for row in after[1]} == {revision(e) for e in events if e != old}
            assert len(after[3]) == int(published)
        assert response(client, *words) == reply
        with closing(sqlite3.connect(path)) as reader:
            assert rows(reader) == after
        assert response(client, "store", "check")["events"] == len(events)

    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP VIEW object_heads")
    interrupt_wal(client, path, ("store", "rebuild"))
    client.run("store", "check", error="index_mismatch")
    client.run("store", "rebuild")
    with closing(sqlite3.connect(path)) as reader:
        assert rows(reader) == after
    assert response(client, "store", "check")["receipts"] == 1
    return "wal_retries"


def limit_file_size():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024, 256 * 1024))


def run(binary, root):
    path = root / "trail.sqlite3"
    client = Client(binary, root)
    with closing(sqlite3.connect(path)) as db:
        db.executescript((ROOT / "fixtures/wp-01.sql").read_text())
        identity, = db.execute("SELECT store_id FROM authority").fetchone()
    during_write(client, path, "store", "check")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (0,)
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name='refs'").fetchone()
    assert response(client, "store", "check")["store_id"] == identity

    source = FIXTURES / "valid/S1.json"
    batch = root / "packet.json"
    batch.write_bytes(canonical(packet(*(fixture(name) for name in ("D1", "R1", "R2")))))
    for words in (("event", "ingest", source), ("event", "import", batch),
                  ("ref", "cas", FIXTURES / "cas/claim.json")):
        before = response(client, "store", "check"), client.run("event", "export")
        during_write(client, path, *words)
        assert (response(client, "store", "check"), client.run("event", "export")) == before
        client.run(*words)
    expected = response(client, "store", "check")
    assert (expected["events"], expected["refs"], expected["receipts"]) == (4, 1, 1)
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TABLE event_strings")
    during_write(client, path, "store", "rebuild")
    client.run("store", "check", error="index_mismatch")
    client.run("store", "rebuild")
    assert response(client, "store", "check") == expected

    # Constrain just this writer. Its event cannot fit in the allowed database file.
    big = root / "body.json"
    big.write_bytes(canonical({**fixture("R2"), "text": "x" * (2 * 1024 * 1024)}))
    result = subprocess.run([*client.command, "event", "ingest", big], capture_output=True,
                            preexec_fn=limit_file_size)
    assert result.returncode == 1 and json.loads(result.stderr)["code"] == "store_io", result
    assert response(client, "store", "check") == expected
    client.run("event", "ingest", big)

    failed = root / "limited"
    before = response(client, "store", "check")
    result = subprocess.run([*client.command, "store", "backup", failed],
                            capture_output=True, preexec_fn=limit_file_size)
    assert result.returncode == 1 and not result.stdout and json.loads(result.stderr)["code"] == "store_io", result
    assert not (failed / "trail.sqlite3").exists()
    assert response(client, "store", "check") == before

    dest = root / "snapshot"
    # SQLite may write a nonempty -journal before writing the snapshot itself.
    def snapshot_started():
        return any(f.stat().st_size for f in dest.glob(".backup-" + "?" * 32) if f.is_file())

    interrupt([*client.command, "store", "backup", dest], snapshot_started)
    assert snapshot_started()
    assert not (dest / "trail.sqlite3").exists()
    assert response(client, "store", "backup", root / "retry") == response(client, "store", "check")
    return "rollback_and_backup"


def interrupted_cuts(binary, root, journal):
    client = Client(binary, root)
    client.run("init", "--journal", journal)
    path = root / "trail.sqlite3"

    def retained():
        with closing(sqlite3.connect(path)) as db:
            tables = db.execute("SELECT name FROM sqlite_schema WHERE name IN ('read_members','read_cuts')")
            return {name: db.execute(f"SELECT * FROM {name} ORDER BY 1").fetchall() for name, in tables}

    for count, name in enumerate(("S1", "D1"), 1):
        client.ingest(fixture(name))
        before = retained()
        if journal == "wal":
            interrupt_wal(client, path, ("event", "cut"))
        else:
            during_write(client, path, "event", "cut")
        assert retained() == before
        cut = response(client, "event", "cut")
        assert cut["events"] == count and response(client, "event", "cut") == cut
        assert response(client, "store", "check")["events"] == count
    return "cut_" + journal


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", required=True, type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    binary = args.bin.resolve(strict=True)
    completed = []
    with TemporaryDirectory(prefix="trail-interrupt-") as folder:
        for journal in ("wal", "delete"):
            completed.append(interrupted_cuts(binary, Path(folder) / f"cuts-{journal}", journal))
        completed.append(wal_retries(binary, Path(folder) / "wal"))
        completed.append(run(binary, Path(folder)))
    finish("interruptions", completed, ("cut_wal", "cut_delete", "wal_retries", "rollback_and_backup"))
    print("PASS WAL and rollback interruptions, lost replies, rebuild and failed snapshots")
