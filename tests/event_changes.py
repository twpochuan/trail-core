"""Exercise an application checkpoint with whole-interval event admission."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile

from event_pages import capture, expected, page, request, traverse
from history_reads import correction, deliver, key, verify
from native_cases import finish
from store_exchange import canonical, coordinate, fixture, init, packet, response, revision
from wire_fixtures import Client, ROOT, load_json


def changes(lower, upper, **limits):
    return request(upper, {"since": lower}, **limits)


def stage(sender, req):
    # One trusted CLI per page. Keep the claimed IDs for import verification.
    items = traverse(sender, req)
    return {**packet(), "events": [
        {"revision_id": item["revision_id"], "body": item["body"]} for item in items
    ]}


def publish(receiver, update, inserted):
    reply = response(receiver, "event", "import", "-", body=update)
    assert canonical(reply) == canonical({"inserted": inserted})


def checkpoint(path, cut):
    # This small consumer owns one private replica and serializes deliveries.
    tmp = path.with_suffix(".next")
    tmp.write_text(cut, encoding="ascii")
    tmp.replace(path)


def interrupted(binary, root):
    answers, r = correction()
    sender = init(binary, root / "sender")
    receiver = init(binary, root / "replica")
    position = root / "checkpoint"
    labels = answers["A"]["batch"]
    deliver(sender, [r[n] for n in labels], 3)
    a = capture(sender, 3)
    publish(receiver, stage(sender, request(a)), 3)
    checkpoint(position, a)
    start = receiver.run("event", "export")

    update = [r[n] for n in answers["B"]["batch"]]
    deliver(sender, update, 2)
    b = capture(sender, 5)
    baseline = sender.run("event", "export")
    req = changes(a, b)
    first = page(sender, req)
    assert first["next"] and first["items"] == expected([r["Q3"]])
    last = page(sender, {**req, "after": first["next"]})
    assert last["next"] is None and last["items"] == expected([r["E2"]])
    budget = max(len(canonical(part)) + 1 for part in (first, last))
    req = changes(a, b, limit=10, max_bytes=budget)
    assert page(sender, req) == first
    page(sender, {**req, "max_bytes": len(canonical(first))}, "page_too_small")

    # Interrupt a split delivery. The first creation alone would be admissible.
    # The consumer has received it but has not published it or advanced.
    before = position.read_bytes()
    assert before.decode() == a and receiver.run("event", "export") == start
    verify(receiver, r, labels, answers["A"])
    later = {**r["E2"], "parents": [revision(r["E2"])], "text": "Follow-up"}
    deliver(sender, [later], 1)
    c = capture(sender, 6)
    sender.run("store", "rebuild")
    assert page(sender, {**req, "after": first["next"]}) == last
    assert traverse(sender, changes(b, c)) == expected([later])
    assert traverse(sender, changes(a, c)) == expected(update, [later])
    assert traverse(sender, changes(b, b)) == []
    page(sender, changes(b, a), "invalid_interval")
    page(sender, changes("other", b), "cut_unavailable")
    page(sender, changes(a, "other"), "cut_unavailable")
    for bad in (request(b), changes(a, c), changes(b, b)):
        page(sender, {**bad, "after": first["next"]}, "invalid_cursor")
    for query in ({"since": None}, {"since": ""}, {"since": True}, {"since": a, "kind": "example/question"}):
        page(sender, request(b, query), "invalid_request")

    # Simulate a rejected import, then a lost success reply. Each attempt
    # starts from the last durable cut, even after the sender advances.
    pending = root / "pending"

    def pending_batch():
        lower = position.read_text(encoding="ascii")
        upper = pending.read_text(encoding="ascii")
        return stage(sender, changes(lower, upper))

    checkpoint(pending, b)
    batch = pending_batch()
    assert batch == packet(r["Q3"], r["E2"])
    missing = {**later, "parents": ["sha256:" + "0" * 64]}
    bad = packet(r["Q3"], r["E2"], missing)
    receiver.run("event", "import", "-", data=canonical(bad), error="missing_parent")
    assert receiver.run("event", "export") == start and position.read_bytes() == before
    fresh = init(binary, root / "no-parents")
    fresh.run("event", "import", "-", data=canonical(batch), error="missing_parent")
    assert response(fresh, "event", "export") == packet()
    publish(receiver, batch, 2)
    assert position.read_bytes() == before and receiver.run("event", "export") == baseline
    retry = pending_batch()
    assert retry == batch
    publish(receiver, retry, 0)
    pending.replace(position)
    assert position.read_text(encoding="ascii") == b
    receiver.run("store", "rebuild")
    verify(receiver, r, labels + answers["B"]["batch"], answers["B"])
    checkpoint(pending, c)
    # The insertion count alone cannot expose a redundant fetch from the older cut.
    following = pending_batch()
    assert following == packet(later)
    publish(receiver, following, 1)
    pending.replace(position)
    assert position.read_text(encoding="ascii") == c
    assert receiver.run("event", "export") == sender.run("event", "export")
    return "interrupted"


def late_review(binary, root):
    source, review, decision = load_json(ROOT / "fixtures/git-handoff/events.json")["events"]
    assert source["revision_id"] < review["revision_id"] < decision["revision_id"]
    sender = init(binary, root / "git")
    receiver = init(binary, root / "index")
    deliver(sender, [source["body"], decision["body"]], 2)
    a = capture(sender, 2)
    publish(receiver, stage(sender, request(a)), 2)
    deliver(sender, [review["body"]], 1)
    b = capture(sender, 3)
    delta = stage(sender, changes(a, b))
    assert delta == {**packet(), "events": [review]}
    publish(receiver, delta, 1)
    assert receiver.run("event", "export") == sender.run("event", "export")
    target = decision["body"]
    incoming = response(receiver, "event", "incoming", *key(target), "--rev", revision(target))
    assert canonical(incoming) == canonical([
        {"source": coordinate(review["body"]), "to": coordinate(target), "current": True,
         "verb": review["body"]["edges"][0]["verb"]}])
    return "late_review"


def gap(binary, root):
    left = init(binary, root / "left")
    source, decision, old, new = [fixture(n) for n in ("S1", "D1", "R1", "R2")]
    empty = capture(left, 0)
    deliver(left, [decision], 1)
    a = capture(left, 1)
    assert traverse(left, changes(empty, a)) == expected([decision])
    left.run("store", "backup", root / "shared")
    Client(binary, root / "shared").run("store", "restore", root / "right")
    right = Client(binary, root / "right")
    deliver(left, [source, old], 2)
    b = capture(left, 3)
    part = page(left, changes(a, b))
    assert part["next"]
    # Same upper cut and a valid position in both ranges. The lower cut changed.
    page(left, changes(empty, b, after=part["next"]), "invalid_cursor")
    deliver(right, [new, old], 2)
    c = capture(right, 3)
    assert c != b
    # One item per page in digest order. The child arrives first, so
    # publishing page by page would fail on a valid change.
    assert revision(new) < revision(old) and new["parents"] == [revision(old)]
    delta = stage(right, changes(a, c))
    assert delta == packet(new, old)
    replica = init(binary, root / "ordered")
    publish(replica, stage(right, request(a)), 1)
    publish(replica, delta, 2)
    assert replica.run("event", "export") == right.run("event", "export")
    # A lost import reply can leave the replica at B with only A applied
    # in its checkpoint. Keep the pending B token to detect the divergence.
    pending = init(binary, root / "lost-reply")
    applied, target = root / "applied", root / "target"
    publish(pending, stage(left, request(a)), 1)
    checkpoint(applied, a)
    checkpoint(target, b)
    publish(pending, stage(left, changes(a, b)), 2)
    retry = changes(applied.read_text(encoding="ascii"), target.read_text(encoding="ascii"))
    page(right, retry, "cut_unavailable")
    # Negative control. Forgetting B and applying (A, C] here would
    # succeed but silently keep a source that is absent at C.
    publish(pending, stage(right, changes(a, c)), 1)
    assert pending.read(source, revision(source)) == canonical(source) + b"\n"
    assert pending.run("event", "export") != right.run("event", "export")
    page(right, changes(a, b, after=part["next"]), "cut_unavailable")
    page(right, changes(b, c), "cut_unavailable")
    page(right, changes(a, c, after=part["next"]), "invalid_cursor")
    # Start over in a fresh replica. Discard the partial delivery and mark
    # the unavailable interval unknown. No claim about intermediate heads.
    copy = init(binary, root / "new-baseline")
    publish(copy, stage(right, request(c)), 3)
    assert copy.run("event", "export") == right.run("event", "export")
    copy.read(source, revision(source), error="revision_not_found")
    deliver(right, [source], 1)
    d = capture(right, 4)
    resumed = stage(right, changes(c, d))
    assert resumed == packet(source)
    publish(copy, resumed, 1)
    assert copy.run("event", "export") == right.run("event", "export")
    assert copy.read(source, revision(source)) == canonical(source) + b"\n"

    # The lower boundary must still exist even when resuming farther ahead.
    with closing(sqlite3.connect(root / "left/trail.sqlite3")) as db:
        db.execute("DELETE FROM read_members WHERE position=1")
        db.commit()
    page(left, changes(empty, b), "damaged_history")
    for after in (None, part["next"]):
        page(left, changes(a, b, after=after), "damaged_history")
    return "gap"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    with tempfile.TemporaryDirectory(prefix="trail-changes-") as directory:
        binary = args.bin.resolve(strict=True)
        completed = []
        for exercise in (interrupted, late_review, gap):
            completed.append(exercise(binary, Path(directory)))
    finish("event_changes", completed, ("interrupted", "late_review", "gap"))
    print("PASS bounded event changes, interrupted delivery, replay, late review and new baseline")
