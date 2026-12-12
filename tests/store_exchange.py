"""Exercise packet exchange, indexed lookups and ref arbitration through separate CLI processes."""
import argparse
import json
import sqlite3
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from wire_fixtures import Client, FIXTURES, canonical, revision


def fixture(name):
    return json.loads((FIXTURES / "valid" / (name + ".json")).read_bytes())


def coordinate(body):
    return {**body["object"], "revision_id": revision(body)}


def packet(*bodies):
    return {"format": "trail-core/packet/1",
            "events": [{"revision_id": revision(body), "body": body} for body in bodies]}


def response(client, *words, body=None):
    return json.loads(client.run(*words, data=canonical(body) if body is not None else None))


def init(binary, directory):
    client = Client(binary, directory)
    client.run("init")
    return client


def accept(client, request, generation):
    expected = {"code": "ok", "generation": generation, "target": request["target"]}
    assert response(client, "ref", "cas", "-", body=request) == expected
    return expected


def refuse(client, request, code):
    proc = subprocess.run([*client.command, "ref", "cas", "-"],
                          input=canonical(request), capture_output=True)
    assert proc.returncode and not proc.stdout and json.loads(proc.stderr) == {"code": code}, (
        request, code, proc.returncode, proc.stdout, proc.stderr)


def check_packet(binary, root):
    source, decision, old, new = (fixture(n) for n in ("S1", "D1", "R1", "R2"))
    sender = init(binary, root / "sender")
    receiver = init(binary, root / "receiver")

    def identity(directory):
        # Each CLI process has closed and checkpointed this disposable store.
        uri = (directory / "trail.sqlite3").as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            return db.execute("SELECT store_id FROM authority").fetchone()[0]

    original_ids = [identity(root / name) for name in ("sender", "receiver")]
    assert len(set(original_ids)) == 2

    # D1 cites the exact S1 revision before its destination arrives.
    sender.ingest(decision)
    assert sender.read(decision, revision(decision)) == canonical(decision) + b"\n"
    sender.read(source, revision(source), error="revision_not_found")
    assert response(sender, "event", "import", "-", body=packet()) == {"inserted": 0}
    transfer = packet(new, decision, new, old, source)
    assert response(sender, "event", "import", "-", body=transfer) == {"inserted": 3}
    assert response(sender, "event", "import", "-", body=transfer) == {"inserted": 0}

    claim = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    accept(sender, claim, 1)
    exported = sender.run("event", "export")
    expected = packet(*sorted((source, decision, old, new), key=revision))
    assert json.loads(exported) == expected
    assert response(receiver, "event", "import", "-", body=expected) == {"inserted": 4}
    assert receiver.run("event", "export") == exported
    assert [identity(root / name) for name in ("sender", "receiver")] == original_ids
    for body in (source, decision, old, new):
        assert receiver.read(body, revision(body)) == canonical(body) + b"\n"
    assert response(receiver, "ref", "get", claim["ref_key"]) == {
        "code": "ok", "generation": 0, "target": None}
    accept(receiver, {**claim, "ref_key": "refs/work/other"}, 1)

    tampered = packet(decision)
    tampered["events"][0]["body"] = {**decision, "text": "Different contents"}
    novel = {**decision, "parents": [revision(decision)], "text": "A valid next revision"}
    missing = "sha256:" + "0" * 64
    # The second member depends on the first, so ancestry ordering must stage it first.
    late_failure = {**novel, "parents": sorted([revision(novel), missing])}
    for invalid, code in [
        ({**packet(), "format": "trail-core/packet/99"}, "unsupported_packet_format"),
        ({"format": expected["format"], "events": [{}]}, "invalid_packet"),
        (tampered, "digest_mismatch"),
        (packet(novel, late_failure), "missing_parent"),
    ]:
        receiver.run("event", "import", "-", data=canonical(invalid), error=code)
        assert receiver.run("event", "export") == exported
    receiver.read(novel, revision(novel), error="revision_not_found")
    key = decision["object"]
    assert response(receiver, "event", "get", key["origin_store_id"], key["object_ulid"]) == [
        coordinate(decision)]


def check_queries(binary, root):
    client = init(binary, root / "queries")
    source, decision, old, new = (fixture(n) for n in ("S1", "D1", "R1", "R2"))
    assert response(client, "event", "import", "-", body=packet(new, old, decision, source)) == {
        "inserted": 4}
    lookup = {"op": "lookup_alias", "key": "brief/alias", "value": "notes"}
    both = {"objects": [source["object"], old["object"]]}
    assert response(client, "alias", "lookup", "-", body=lookup) == both

    # Both fork heads initially match. One later drops its alias and adds a structured annotation.
    fork = {**new, "text": "A second review head"}
    client.ingest(fork)
    assert response(client, "alias", "lookup", "-", body=lookup) == both
    change = {**fork, "parents": [revision(fork)], "edges": [],
              "annotations": {"custom/tag": ["notes"]}}
    client.ingest(change)
    assert response(client, "alias", "lookup", "-", body={**lookup, "key": "custom/tag"}) == {
        "objects": []}
    assert response(client, "alias", "lookup", "-", body=lookup) == both
    assert response(client, "alias", "lookup", "-", body={**lookup, "value": "Notes"}) == {
        "objects": []}
    origin, obj = old["object"]["origin_store_id"], old["object"]["object_ulid"]
    assert response(client, "event", "get", origin, obj) == [
        coordinate(body) for body in sorted((change, new), key=revision)]
    target = coordinate(decision)
    arguments = ("event", "incoming", target["origin_store_id"], target["object_ulid"])
    result = response(client, *arguments, "--rev", target["revision_id"])
    assert result == [{"source": coordinate(body), "verb": "contradicts", "to": target,
                       "current": body == new} for body in sorted((old, fork, new), key=revision)]
    for wrong in ({**target, "origin_store_id": origin}, {**target, "object_ulid": obj}):
        assert response(client, "event", "incoming", wrong["origin_store_id"],
                        wrong["object_ulid"], "--rev", wrong["revision_id"]) == []
        client.run("event", "get", wrong["origin_store_id"], wrong["object_ulid"],
                   "--rev", wrong["revision_id"], error="revision_not_found")
    amended = {**decision, "parents": [target["revision_id"]], "text": "Amended decision"}
    revised_target = coordinate(amended)
    separate = {**change, "parents": [revision(change)],
                "edges": [{"verb": "verifies", "to": revised_target}]}
    client.ingest(amended)
    client.ingest(separate)
    assert response(client, *arguments, "--rev", revised_target["revision_id"]) == [
        {"source": coordinate(separate), "verb": "verifies", "to": revised_target, "current": True}]
    assert response(client, *arguments, "--rev", target["revision_id"]) == result
    last = {**new, "parents": [revision(new)], "annotations": {}}
    client.ingest(last)
    assert response(client, "alias", "lookup", "-", body=lookup) == {"objects": [source["object"]]}


def race(client, requests):
    # Both OS processes exist before either receives its request. Each owns its connection.
    args = [*client.command, "ref", "cas", "-"]
    pipes = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with subprocess.Popen(args, **pipes) as first, subprocess.Popen(args, **pipes) as second:
        with ThreadPoolExecutor(max_workers=2) as threads:
            attempts = [threads.submit(p.communicate, canonical(req), timeout=20)
                        for p, req in zip((first, second), requests)]
            outputs = [attempt.result() for attempt in attempts]
        results = []
        for process, (out, err) in zip((first, second), outputs):
            if process.returncode == 0:
                assert not err
                results.append(json.loads(out))
            else:
                assert not out
                results.append(json.loads(err))
    assert sorted(result["code"] for result in results) == ["generation_conflict", "ok"], results
    index = next(i for i, result in enumerate(results) if result["code"] == "ok")
    assert results[1 - index] == {"code": "generation_conflict"}
    return requests[index], results[index]


def check_cas(binary, root):
    client = init(binary, root / "cas")
    source, decision = fixture("S1"), fixture("D1")
    client.ingest(source)
    client.ingest(decision)
    claim = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    clear = {**claim, "request_id": "B", "expected_generation": 1, "target": None}
    reclaim = {**claim, "caller": "blair", "request_id": "C", "expected_generation": 2}
    accept(client, claim, 1)
    accept(client, clear, 2)
    latest = accept(client, reclaim, 3)
    accept(client, clear, 2)
    assert response(client, "ref", "get", claim["ref_key"]) == latest
    refuse(client, {**claim, "ref_key": "refs/work/other"}, "request_id_conflict")
    refuse(client, {**claim, "extra": True}, "invalid_request")
    missing = {**coordinate(source), "revision_id": revision(decision)}
    fresh = {**claim, "request_id": "fresh", "target": missing}
    refuse(client, fresh, "generation_conflict")
    refuse(client, {**fresh, "expected_generation": 3}, "target_not_found")
    assert response(client, "ref", "get", claim["ref_key"]) == latest
    accept(client, {**fresh, "expected_generation": 3, "target": coordinate(source)}, 4)

    candidates = [
        {**claim, "ref_key": "refs/work/race", "caller": "alex", "request_id": "race-a"},
        {**claim, "ref_key": "refs/work/race", "caller": "blair", "request_id": "race-b",
         "target": coordinate(source)},
    ]
    winner, receipt = race(client, candidates)
    assert receipt == {"code": "ok", "generation": 1, "target": winner["target"]}
    reopened = Client(binary, root / "cas")
    assert response(reopened, "ref", "get", winner["ref_key"]) == receipt
    assert accept(reopened, winner, 1) == receipt
    assert response(reopened, "ref", "get", winner["ref_key"]) == receipt

    # Losing a durable table must never turn an accepted ref into a fresh generation.
    path = root / "cas" / "trail.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TABLE refs")
    reopened.run("ref", "get", winner["ref_key"], error="store_database")
    reopened.run("init", "--journal", "delete", error="store_database")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name='refs'").fetchone()


def check_schema(binary, root):
    path = root / "trail.sqlite3"
    client = Client(binary, root)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("PRAGMA journal_mode=DELETE; PRAGMA user_version=2; CREATE TABLE future(x);")
    before = path.read_bytes()
    client.run("init", "--journal", "wal", error="unsupported_store_schema")
    client.run("event", "export", error="unsupported_store_schema")
    assert path.read_bytes() == before


if __name__ == "__main__":
    checks = {"packet": check_packet, "queries": check_queries, "cas": check_cas, "schema": check_schema}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--group", choices=["all", *checks], default="all")
    args = parser.parse_args()
    binary = args.bin.resolve(strict=True)
    for name, check in checks.items():
        if args.group in ("all", name):
            with tempfile.TemporaryDirectory(prefix=f"trail-{name}-") as directory:
                check(binary, Path(directory))
            print(f"PASS store exchange: {name}")
