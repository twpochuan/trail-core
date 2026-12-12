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

from store_exchange import fixture, packet, response
from wire_fixtures import Client, FIXTURES, ROOT, canonical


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

    dest = root / "snapshot"
    # SQLite may write a nonempty -journal before writing the snapshot itself.
    def snapshot_started():
        return any(f.stat().st_size for f in dest.glob(".backup-" + "?" * 32) if f.is_file())

    interrupt([*client.command, "store", "backup", dest], snapshot_started)
    assert snapshot_started()
    assert not (dest / "trail.sqlite3").exists()
    assert response(client, "store", "backup", root / "retry") == response(client, "store", "check")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="trail-interrupt-") as folder:
        run(args.bin.resolve(strict=True), Path(folder))
    print("PASS interrupted migration, admission, import, CAS, rebuild, snapshot and file limit")
