"""Study local admission order using only synthetic rows and disposable SQLite databases."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import platform
import sqlite3
from statistics import median
import tempfile
import time

AUTHORITY = "11111111-1111-4111-8111-111111111111"


def initialize(db, record):
    db.execute("CREATE TABLE facts (id TEXT PRIMARY KEY, body BLOB)")
    if record:
        db.execute("CREATE TABLE batches (seq INTEGER PRIMARY KEY, authority TEXT, added TEXT)")


def stage(db, rows, record=True):
    # The caller commits or rolls back both writes together.
    db.execute("BEGIN IMMEDIATE")
    added = []
    for row in rows:
        change = db.execute("INSERT INTO facts VALUES (?, ?) ON CONFLICT(id) DO NOTHING", row)
        if record and change.rowcount:
            added.append(row[0])
    if added:
        db.execute("INSERT INTO batches(authority, added) VALUES (?, ?)",
                   (AUTHORITY, json.dumps(sorted(added), separators=(",", ":"))))


def facts(db):
    return {row[0] for row in db.execute("SELECT id FROM facts")}


def batches(db):
    return [(seq, authority, json.loads(added))
            for seq, authority, added in db.execute("SELECT * FROM batches ORDER BY seq")]


def at(baseline, log, cut):
    # Cut zero is the retained starting observation. Only complete logs are modeled.
    if cut < 0 or cut > len(log):
        return None
    return baseline.union(*(added for _, _, added in log[:cut]))


def exercise(rows):
    a, b, c, d, e = sorted(rows[:5])
    with closing(sqlite3.connect(":memory:")) as left, closing(sqlite3.connect(":memory:")) as right:
        initialize(left, True)
        with left:
            stage(left, [b, a], record=False)
        baseline = facts(left)
        left.backup(right)
        stage(left, [c, d, e])
        assert len(batches(left)) == 1 and len(facts(left)) == 5
        left.rollback()
        assert facts(left) == baseline and batches(left) == []

        # Two descendants of one backup accept the same revisions in different batches.
        for group in ([e, d], [e, d], [d, c, c]):
            with left:
                stage(left, group)
        for group in ([c], [d, e]):
            with right:
                stage(right, group)
        first, second = batches(left), batches(right)
        assert first == [(1, AUTHORITY, [d[0], e[0]]), (2, AUTHORITY, [c[0]])]
        assert second == [(1, AUTHORITY, [c[0]]), (2, AUTHORITY, [d[0], e[0]])]
        assert at(baseline, first, -1) is None
        assert at(baseline, first, 0) == baseline == {a[0], b[0]}
        assert at(baseline, first, 1) != at(baseline, second, 1)
        assert at(baseline, first, 2) == facts(left) == facts(right) == at(baseline, second, 2)


def measure(rows, size, record):
    with tempfile.TemporaryDirectory(prefix="admissions-") as directory:
        path = Path(directory) / "study.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA page_size=4096")
            mode, = db.execute("PRAGMA journal_mode=WAL").fetchone()
            assert mode == "wal" and db.execute("PRAGMA page_size").fetchone() == (4096,)
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA wal_autocheckpoint=0")
            initialize(db, record)
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            start = time.perf_counter_ns()
            for offset in range(0, len(rows), size):
                with db:
                    stage(db, rows[offset:offset + size], record)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            wal = Path(str(path) + "-wal").stat().st_size
            assert facts(db) == {key for key, _ in rows}
            if record:
                log = batches(db)
                assert len(log) == len(rows) // size and at(set(), log, len(log)) == facts(db)
        return dict(ms=round(elapsed, 3), wal_bytes=wal, db_bytes=path.stat().st_size)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    bodies = [f"{i:0256d}".encode() for i in range(1000)]
    rows = [("sha256:" + sha256(body).hexdigest(), body) for body in bodies]
    exercise(rows)
    results = []
    for size in (1, 25):
        trials = {"observations": [], "with_batches": []}
        for order in ((False, True), (True, False), (False, True)):
            for record in order:
                label = "with_batches" if record else "observations"
                trials[label].append(measure(rows, size, record))
        results.append(dict(rows_per_commit=size, trials=trials, medians={
            label: {k: median(t[k] for t in samples) for k in samples[0]}
            for label, samples in trials.items()}))
    print(json.dumps(dict(host=platform.platform(), python=platform.python_version(),
                          sqlite=sqlite3.sqlite_version, rows=len(rows), results=results), indent=2))
