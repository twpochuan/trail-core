"""Exercise packet exchange, indexed lookups and ref arbitration through separate CLI processes."""
import argparse
import json
import sqlite3
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from native_cases import finish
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
    assert response(sender, "store", "check")["events"] == 1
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
    local = {**claim, "ref_key": "refs/work/other"}
    receipt = accept(receiver, local, 1)
    query = dict(op="receipt", store_id=original_ids[1], caller=local["caller"], request_id=local["request_id"])
    snapshot = response(receiver, "store", "check")

    novel = {**decision, "parents": [revision(decision)], "text": "A valid next revision"}
    conflict = {**decision, "text": "Another creation for the same object"}
    tampered = packet(novel, decision)
    tampered["events"][1]["revision_id"] = "sha256:" + "f" * 64
    missing = "sha256:" + "0" * 64
    # Each invalid child depends on the valid new revision, forcing it to be staged first.
    child = {**novel, "parents": [revision(novel)]}
    late_failure = {**novel, "parents": sorted([revision(novel), missing])}
    related = {**novel, "parents": sorted([revision(decision), revision(novel)])}
    for invalid, code in [
        ({**packet(), "format": "trail-core/packet/99"}, "unsupported_packet_format"),
        ({"format": expected["format"], "events": [{}]}, "invalid_packet"),
        (tampered, "digest_mismatch"),
        (packet(conflict, novel), "origin_conflict"),
        (packet(novel, late_failure), "missing_parent"),
        (packet(novel, {**child, "object": source["object"]}), "cross_object_parent"),
        (packet(novel, {**child, "kind": source["kind"]}), "kind_mismatch"),
        (packet(novel, related), "related_merge_parents"),
    ]:
        receiver.run("event", "import", "-", data=canonical(invalid), error=code)
        assert receiver.run("event", "export") == exported
        key = decision["object"]
        assert response(receiver, "event", "get", key["origin_store_id"], key["object_ulid"]) == [
            coordinate(decision)]
        assert response(receiver, "ref", "get", local["ref_key"]) == receipt
        stored = response(receiver, "ref", "receipt", "-", body=query)["receipt"]
        assert canonical(stored) == canonical({"intent": local, "reply": receipt}), code
        assert response(receiver, "store", "check") == snapshot, code
    receiver.read(novel, revision(novel), error="revision_not_found")
    return "packet"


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
    for body in (decision, amended):
        assert client.read(body, revision(body)) == canonical(body) + b"\n"
    client.ingest(separate)
    assert response(client, *arguments, "--rev", revised_target["revision_id"]) == [
        {"source": coordinate(separate), "verb": "verifies", "to": revised_target, "current": True}]
    assert response(client, *arguments, "--rev", target["revision_id"]) == result
    last = {**new, "parents": [revision(new)], "annotations": {}}
    client.ingest(last)
    assert response(client, "alias", "lookup", "-", body=lookup) == {"objects": [source["object"]]}
    return "queries"


def race(client, requests, command=("ref", "cas")):
    # Both OS processes exist before either receives its request. Each owns its connection.
    args = [*client.command, *command, "-"]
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
                result = json.loads(out)
                assert result.get("code", "ok") == "ok", result
            else:
                assert not out
                result = json.loads(err)
                assert command == ("ref", "cas") and result == {"code": "generation_conflict"}, result
            results.append(result)
    return results


def check_retry(binary, root):
    client = init(binary, root / "retry")
    source, decision, old, new = (fixture(n) for n in ("S1", "D1", "R1", "R2"))
    assert race(client, [source] * 2, ("event", "ingest")) == [coordinate(source)] * 2
    transfer = packet(new, source, decision, old)
    replies = race(client, [transfer] * 2, ("event", "import"))
    assert sorted(reply["inserted"] for reply in replies) == [0, 3]
    assert response(client, "event", "import", "-", body=transfer) == {"inserted": 0}
    expected = packet(*sorted((source, decision, old, new), key=revision))
    assert response(client, "event", "export") == expected

    claim = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    receipt = {"code": "ok", "generation": 1, "target": coordinate(decision)}
    assert race(client, [claim] * 2) == [receipt] * 2
    assert response(client, "store", "check")["receipts"] == 1
    later = accept(client, {**claim, "request_id": "move", "expected_generation": 1,
                            "target": coordinate(new)}, 2)
    assert race(client, [claim] * 2) == [receipt] * 2
    refuse(client, {**claim, "target": None}, "request_id_conflict")
    refuse(client, {**claim, "expected_generation": 2}, "request_id_conflict")
    assert response(client, "ref", "get", claim["ref_key"]) == later
    assert response(client, "store", "check")["receipts"] == 2

    # Parentless brief writes allocate fresh keys, even with identical text.
    create = {"actor": "alex", "text": "Decide", "cites": [coordinate(source)]}
    first, second = race(client, [create] * 2, ("brief", "decide"))
    assert first["object_ulid"] != second["object_ulid"]
    change = {**create, "parent": first, "text": "Revise"}
    left, right = race(client, [change] * 2, ("brief", "decide"))
    assert left == right and left != first
    obj = first["origin_store_id"], first["object_ulid"]
    assert response(client, "event", "get", *obj) == [left]
    revised = response(client, "event", "get", *obj, "--rev", left["revision_id"])
    assert revised["parents"] == [first["revision_id"]] and revised["text"] == change["text"]
    assert response(client, "store", "check")["events"] == 7
    return "retry"


def check_cas(binary, root):
    client = init(binary, root / "cas")
    trace = json.loads((FIXTURES / "cas/trace.json").read_bytes())
    for name in trace["events"]:
        client.ingest(fixture(name))
    key = trace["ref_key"]
    assert trace["steps"][0]["request"] == json.loads((FIXTURES / "cas/claim.json").read_bytes())
    assert canonical(response(client, "ref", "get", key)) == canonical(trace["initial"])
    # Each CLI call reopens the same authority, including the replay after reclaim.
    refusals = set()
    replayed_clear = False
    for step in trace["steps"]:
        request, expected = step["request"], step["reply"]
        if expected["code"] == "ok":
            reply = response(client, "ref", "cas", "-", body=request)
            assert canonical(reply) == canonical(expected), (step, reply)
        else:
            refuse(client, request, expected["code"])
            refusals.add(expected["code"])
        if "state" in step:
            assert canonical(response(client, "ref", "get", key)) == canonical(step["state"])
            if expected["code"] == "ok" and expected["target"] is None:
                replayed_clear |= step["state"]["generation"] > expected["generation"]
    assert replayed_clear, "Expected the original clear receipt after reclaim"
    assert {"request_id_conflict", "invalid_request", "generation_conflict", "target_not_found"} <= refusals

    assert canonical(response(client, "ref", "get", key)) == canonical(trace["before_race"])
    candidates = trace["race"]["requests"]
    replies = race(client, candidates)
    final = response(client, "ref", "get", key)
    outcome = {"replies": replies, "final": final}
    assert canonical(outcome) in map(canonical, trace["race"]["outcomes"]), outcome
    winner = candidates[replies.index(final)]
    assert response(client, "ref", "cas", "-", body=winner) == final
    assert response(client, "ref", "get", key) == final

    # Losing a durable table must never turn an accepted ref into a fresh generation.
    path = root / "cas" / "trail.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TABLE refs")
    client.run("ref", "get", key, error="store_database")
    client.run("init", "--journal", "delete", error="store_database")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name='refs'").fetchone()
    return "cas"


def check_receipt(binary, root):
    claim = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    completed_modes = []
    for mode in ("wal", "delete"):
        store = root / mode
        client = Client(binary, store)
        client.run("init", "--journal", mode)
        authority = response(client, "store", "check")["store_id"]
        req = dict(op="receipt", store_id=authority, caller=claim["caller"], request_id=claim["request_id"])

        def lookup(expected, reader=client, **changes):
            query = {**req, **changes}
            result = response(reader, "ref", "receipt", "-", body=query)
            assert canonical(result) == canonical({
                "code": "ok", **{k: query[k] for k in ("store_id", "caller", "request_id")},
                "receipt": expected})

        missing = root / "absent"
        assert not Client(binary, missing).run("ref", "receipt", "-", data=canonical(req), error="store_io")
        assert not missing.exists()
        lookup(None)
        refuse(client, claim, "target_not_found")
        client.ingest(fixture("D1"))
        # A new CAS would now succeed. Looking for a reply cannot attempt it,
        # even while another process holds the writer reservation.
        with closing(sqlite3.connect(store / "trail.sqlite3")) as writer:
            assert writer.execute("PRAGMA journal_mode").fetchone() == (mode,)
            writer.execute("BEGIN IMMEDIATE")
            lookup(None)
        assert response(client, "store", "check")["receipts"] == 0
        assert response(client, "ref", "get", claim["ref_key"])["generation"] == 0
        backup = root / f"{mode}-earlier"
        client.run("store", "backup", backup)
        subprocess.run([*client.command, "ref", "cas", "-"], input=canonical(claim),
                       stdout=subprocess.DEVNULL, check=True)
        original = {"intent": claim, "reply": {"code": "ok", "generation": 1, "target": claim["target"]}}
        with closing(sqlite3.connect(store / "trail.sqlite3")) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("DELETE FROM ref_receipts")
            lookup(original)
            writer.rollback()
        lookup(None, Client(binary, backup))
        lookup(None, caller="other")
        lookup(None, request_id="unknown")
        refuse(client, {**claim, "target": None}, "request_id_conflict")
        lookup(original)
        clear = {**claim, "caller": "other", "expected_generation": 1, "target": None}
        cleared = accept(client, clear, 2)
        client.run("store", "rebuild")
        lookup(original)
        lookup({"intent": clear, "reply": cleared}, caller="other")
        peer = init(binary, root / f"{mode}-peer")
        assert not peer.run("ref", "receipt", "-", data=canonical(req), error="authority_mismatch")
        duplicate = b'{"caller":"alex",' + canonical(req)[1:]
        assert not client.run("ref", "receipt", "-", data=duplicate, error="invalid_request")
        for bad in ({**req, "caller": ""}, {**req, "request_id": ""}, {**req, "request_id": 1},
                    {**req, "store_id": "invalid"}, {**req, "target": None}, {**req, "op": "cas"}, claim):
            assert not client.run("ref", "receipt", "-", data=canonical(bad), error="invalid_request")
        assert response(client, "ref", "get", claim["ref_key"]) == cleared
        assert response(client, "store", "check")["receipts"] == 2

        # A current schema with missing authoritative data is not an empty result.
        with closing(sqlite3.connect(backup / "trail.sqlite3")) as damaged:
            damaged.execute("DROP TABLE refs")
        assert not Client(binary, backup).run("ref", "receipt", "-", data=canonical(req),
                                              error="store_database")
        completed_modes.append(mode)
    assert sorted(completed_modes) == ["delete", "wal"], completed_modes
    return "receipt"


def check_schema(binary, root):
    path = root / "trail.sqlite3"
    client = Client(binary, root)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("PRAGMA journal_mode=DELETE; PRAGMA user_version=2; CREATE TABLE future(x);")
    before = path.read_bytes()
    client.run("init", "--journal", "wal", error="unsupported_store_schema")
    client.run("event", "export", error="unsupported_store_schema")
    request = dict(op="receipt", store_id=fixture("D1")["object"]["origin_store_id"], caller="alex", request_id="A")
    client.run("ref", "receipt", "-", data=canonical(request), error="unsupported_store_schema")
    assert path.read_bytes() == before
    return "schema"


if __name__ == "__main__":
    checks = {"packet": check_packet, "queries": check_queries, "retry": check_retry,
              "cas": check_cas, "receipt": check_receipt, "schema": check_schema}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--group", choices=["all", *checks], default="all")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    binary = args.bin.resolve(strict=True)
    completed = []
    groups = checks if args.group == "all" else (args.group,)
    for name in groups:
        with tempfile.TemporaryDirectory(prefix=f"trail-{name}-") as directory:
            result = checks[name](binary, Path(directory))
        assert result == name, (name, result)
        completed.append(result)
        print(f"PASS store exchange: {name}")
    if args.group == "all":
        finish("store_exchange", completed, ("packet", "queries", "retry", "cas", "receipt", "schema"))
    else:
        assert completed == [args.group], completed
