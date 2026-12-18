"""Compare retained event pages with independent answers in fresh CLI processes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile

from history_reads import correction, deliver
from native_cases import finish
from store_exchange import accept, canonical, coordinate, fixture, init, response, revision
from wire_fixtures import Client


def capture(client, count):
    result = response(client, "event", "cut")
    assert canonical(result) == canonical({"cut": result["cut"], "events": count})
    assert isinstance(result["cut"], str) and result["cut"]
    return result["cut"]


def request(cut, query="all", after=None, limit=1, max_bytes=4096):
    return dict(op="page", cut=cut, query=query, after=after, limit=limit, max_bytes=max_bytes)


def page(client, req, error=None):
    raw = client.run("event", "page", "-", data=canonical(req), error=error)
    if error:
        assert not raw
        return
    result = json.loads(raw)
    assert set(result) == {"items", "next", "cut"} and result["cut"] == req["cut"]
    # Outer member order can vary with the application's serde_json features.
    assert raw.endswith(b"\n") and len(raw) == len(canonical(result)) + 1 <= req["max_bytes"]
    assert isinstance(result["items"], list) and len(result["items"]) <= req["limit"]
    for item in result["items"]:
        assert type(item["current"]) is bool and revision(item["body"]) == item["revision_id"]
    if result["next"] is not None:
        assert result["items"] and isinstance(result["next"], str) and result["next"]
    return result


def traverse(client, req):
    items = []
    positions = set()
    while True:
        part = page(client, req)
        items.extend(part["items"])
        cursor = part["next"]
        if cursor is None:
            return items
        assert cursor not in positions
        positions.add(cursor)
        req = {**req, "after": cursor}


def expected(*groups):
    bodies = [b for group in groups for b in sorted(group, key=revision)]
    parents = {p for b in bodies for p in b["parents"]}
    return [{"revision_id": revision(b), "body": b, "current": revision(b) not in parents}
            for b in bodies]


def fixed_read(binary, root):
    _, r = correction()
    start, change = [r["Q1"], r["E1"], r["Q2"]], [r["E2"], r["Q3"]]
    client = init(binary, root / "live")
    page(client, request("missing"), "cut_unavailable")
    empty = capture(client, 0)
    deliver(client, start, 3)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, other = pool.map(lambda _: capture(client, 3), range(2))
    assert other == a
    query = {"kind": "example/question"}
    req = request(a, query)
    first = page(client, req)
    assert first["next"] and len(first["items"]) == 1
    # Publishing a ref and its receipt must leave the event cut unchanged.
    accept(client, dict(op="cas", ref_key="refs/choice", caller="editor", request_id="choose",
                        expected_generation=0, target=coordinate(r["E1"])), 1)
    assert capture(client, 3) == a
    deliver(client, change, 2)
    b = capture(client, 5)
    deliver(client, change, 0)
    assert capture(client, 5) == b != a
    last = page(client, request(a, query, first["next"], limit=10))
    assert last["next"] is None and len(last["items"]) == 1
    original = expected(start)
    assert first["items"] + last["items"] == [x for x in original if x["body"]["kind"] == query["kind"]]
    assert traverse(client, request(empty)) == []
    assert traverse(client, request(a)) == original
    assert traverse(client, request(b, limit=2)) == expected(start, change)
    for cut in (a, b):
        rows = original if cut == a else expected(start, change)
        for name in ("E1", "E2"):
            target = coordinate(r[name])
            exact = traverse(client, request(cut, {"exact": target}))
            assert exact == [x for x in rows if x["revision_id"] == target["revision_id"]]
            incoming = traverse(client, request(cut, {"incoming": target}))
            assert incoming == [x for x in rows if any(e["to"] == target for e in x["body"]["edges"])]
    for override in ({"cut": b}, {"query": "all"}, {"after": "old/0"}, {"after": first["next"]+"0"}):
        page(client, {**req, "after": first["next"], **override}, "invalid_cursor")
    for override in (dict(limit=0), dict(max_bytes=True), dict(after=3), dict(limit=-1),
                     dict(query=None), dict(query={"exact": r["E1"]["object"]}), dict(other=True),
                     dict(query={"object": coordinate(r["E1"])}), dict(query={"kind": "?"})):
        page(client, {**req, **override}, "invalid_request")
    client.run("event", "page", "-", data=b'{"limit":2,' + canonical(req)[1:], error="invalid_request")
    copy = Client(binary, root / "snapshot")
    client.run("store", "backup", root / "snapshot")
    client.run("store", "rebuild")
    for db in (client, copy):
        assert page(db, req) == first
        assert page(db, request(a, query, first["next"])) == last
        assert traverse(db, request(b)) == expected(start, change)
    return "fixed_read"


def byte_limits(binary, root):
    client = init(binary, root / "bytes")
    _, records = correction()
    body = {**records["Q1"], "text": "\u96ea\u2603\U0001f680\n\t" * 300}
    deliver(client, [body], 1)
    cut = capture(client, 1)
    first = request(cut, limit=2, max_bytes=8192)
    deliver(client, [records["Q2"]], 1)
    two = request(capture(client, 2), limit=2, max_bytes=8192)
    one = {**two, "limit": 1}
    missing = request(cut, {"exact": coordinate(records["E1"])})
    for req in (missing, first, one, two):
        reply = page(client, req)
        size = len(canonical(reply)) + 1
        assert page(client, {**req, "max_bytes": size}) == reply
        less = {**req, "max_bytes": size-1}
        if req == two:
            assert page(client, less) == page(client, one)
        else:
            page(client, less, "page_too_small")
    assert traverse(client, one) == expected([body], [records["Q2"]])
    next_req = {**two, "after": page(client, one)["next"]}
    page(client, {**next_req, "max_bytes": 250}, "page_too_small")
    assert page(client, next_req)["items"] == expected([records["Q2"]])
    # Let a small first page succeed, then retry a much larger final item.
    large = {**body, "text": body["text"] * 2, "parents": [revision(body)]}
    deliver(client, [large], 1)
    req = request(capture(client, 3), limit=10, max_bytes=8192)
    previous = page(client, req)
    assert len(previous["items"]) == 2 and previous["next"]
    retry = {**req, "after": previous["next"]}
    page(client, retry, "page_too_small")
    assert page(client, {**retry, "max_bytes": 16384})["items"] == expected([large])
    return "byte_limits"


def fork_and_missing_target(binary, root):
    client = init(binary, root / "fork")
    source, decision, old, new = [fixture(n) for n in ("S1", "D1", "R1", "R2")]
    # Two different verbs to the same pin still yield one source revision.
    fork = {**new, "text": "Independent opinion",
            "edges": [*new["edges"], {"verb": "verifies", "to": coordinate(decision)}]}
    merged = {**new, "parents": sorted(map(revision, [new, fork])), "edges": []}
    start = [decision, old, new, fork]
    deliver(client, start, 4)
    a = capture(client, 4)
    deliver(client, [source, merged], 2)
    b = capture(client, 6)
    for cut, rows in ((a, expected(start)), (b, expected(start, [source, merged]))):
        rows.sort(key=lambda item: item["revision_id"])
        for target in (source, decision):
            pin = coordinate(target)
            incoming = traverse(client, request(cut, {"incoming": pin}))
            assert canonical(incoming) == canonical(
                [x for x in rows if any(edge["to"] == pin for edge in x["body"]["edges"])])
            assert traverse(client, request(cut, {"exact": pin})) == [x for x in rows if x["body"] == target]
        obj = old["object"]
        assert traverse(client, request(cut, {"object": obj})) == [x for x in rows if x["body"]["object"] == obj]
        # R1 shares S1's ULID and D1 shares S1's origin.
        for other in (obj, decision["object"]):
            wrong = {**other, "revision_id": revision(source)}
            for key in ("exact", "incoming"):
                assert traverse(client, request(cut, {key: wrong})) == []
    return "fork_and_missing_target"


def restored_branches(binary, root):
    original = init(binary, root / "original")
    _, r = correction()
    initial = [r["E1"], r["Q1"]]
    deliver(original, initial, 2)
    a = capture(original, 2)
    first = page(original, request(a))
    # An independent authority has the same events but cannot resume our read.
    peer = init(binary, root / "peer")
    packet = original.run("event", "export")
    peer.run("event", "import", "-", data=packet)
    assert peer.run("event", "export") == packet
    peer_cut = capture(peer, 2)
    assert peer_cut != a
    page(peer, request(a), "cut_unavailable")
    page(peer, request(peer_cut, after=first["next"]), "invalid_cursor")
    original.run("store", "backup", root / "base")
    saved = Client(binary, root / "base")
    branches = []
    # Equal authority, count and last digest. Only the middle member varies.
    variants = sorted([r["Q2"], r["Q3"], r["E2"]], key=revision)
    for i in (0, 1):
        path = root / f"branch-{i}"
        saved.run("store", "restore", path)
        client = Client(binary, path)
        assert page(client, request(a)) == first
        change = [variants[i], variants[2]]
        deliver(client, change, 2)
        token = capture(client, 4)
        assert traverse(client, request(token)) == expected(initial, change)
        assert traverse(client, request(a, after=first["next"])) == expected(initial)[1:]
        branches.append((client, token))
    (left, b), (right, c) = branches
    assert b != c
    position = page(left, request(b))["next"]
    page(right, request(b, after=position), "cut_unavailable")
    page(right, request(c, after=position), "invalid_cursor")
    page(saved, request(b, after=position), "cut_unavailable")
    return "restored_branches"


def damaged_capture(binary, root):
    path = root / "damaged"
    client = init(binary, path)
    deliver(client, [fixture(n) for n in ("S1", "D1", "R1", "R2")], 4)
    cut = capture(client, 4)
    first = page(client, request(cut))
    second = page(client, request(cut, after=first["next"]))
    filtered = {"object": fixture("R1")["object"]}
    reviews = page(client, request(cut, filtered))
    assert reviews["next"]
    with closing(sqlite3.connect(path / "trail.sqlite3")) as db:
        db.execute("UPDATE read_cuts SET token='damaged'")
        db.commit()
        client.run("store", "check", error="damaged_history")
        db.execute("UPDATE read_cuts SET token=?", (cut,))
        # A filter can skip an unrelated row. Check the boundary and the
        # exact seek position independently of contiguous traversal.
        resume_id = reviews["items"][0]["revision_id"]
        for match, value, after in (("position", 4, None), ("revision_id", resume_id, reviews["next"])):
            member = db.execute(f"SELECT position,revision_id FROM read_members WHERE {match}=?",
                                (value,)).fetchone()
            db.execute("DELETE FROM read_members WHERE position=?", (member[0],))
            db.commit()
            page(client, request(cut, filtered, after), "damaged_history")
            db.execute("INSERT INTO read_members VALUES(?,?)", member)
        db.execute("DELETE FROM read_members WHERE position=2")
        db.commit()
    # A gap in the middle, a missing first result after a previous page
    # and a lost resume key must each abort without a partial response.
    for cursor in (None, first["next"], second["next"]):
        page(client, request(cut, after=cursor), "damaged_history")
    for cmd in (("event", "cut"), ("store", "check"), ("store", "rebuild"),
                ("store", "backup", root / "bad-copy")):
        client.run(*cmd, error="damaged_history")
    assert not (root / "bad-copy/trail.sqlite3").exists()
    return "damaged_capture"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    with tempfile.TemporaryDirectory(prefix="trail-pages-") as directory:
        binary = args.bin.resolve(strict=True)
        completed = []
        for exercise in (fixed_read, byte_limits, fork_and_missing_target, restored_branches, damaged_capture):
            completed.append(exercise(binary, Path(directory)))
    finish("event_pages", completed, ("fixed_read", "byte_limits", "fork_and_missing_target",
                                      "restored_branches", "damaged_capture"))
    print("PASS fixed pages, byte budgets, forks, missing targets and retained cut checks")
