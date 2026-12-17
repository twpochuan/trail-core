"""Measure a local fixed read, a full replay and catch-up from a committed baseline."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys
import tempfile
import time

from measure_agents import workload
from measure_workload import ROOT, canonical, coordinate, measure, packet, revision, source_digest


def trial(binary, root, data, limit, max_bytes):
    if not __debug__:
        raise RuntimeError("Python assertions are required")
    initial, update = data
    source, peer, full = (root / name for name in ("source", "peer", "fresh"))
    base, delta = root / "base", root / "delta"
    base.write_bytes(canonical(packet(*initial)))
    delta.write_bytes(canonical(packet(*update)))
    stats = {}

    def run(label, store, *args):
        out, stats[label], _, _ = measure([binary, "--store", store, *args])
        return out

    def run_json(label, store, *args):
        return json.loads(run(label, store, *args))

    def receive(label, store, path, count):
        assert canonical(run_json(label, store, "event", "import", path)) == canonical({"inserted": count})

    def size():
        return sum(p.stat().st_size for p in source.iterdir())

    def read(label, cut, query, after=None, store=source):
        req = dict(op="page", cut=cut, query=query, after=after, limit=limit, max_bytes=max_bytes)
        path = root / "request"
        path.write_bytes(canonical(req))
        raw = run(label, store, "event", "page", path)
        row = json.loads(raw)
        assert row["cut"] == cut and len(raw) <= max_bytes and len(row["items"]) <= limit
        assert row["next"] is None or (row["items"] and isinstance(row["next"], str) and row["next"])
        return row

    for store in (source, peer, full):
        run("init_" + store.name, store, "init")
    receive("initial", source, base, len(initial))
    receive("seed", peer, base, len(initial))
    disk = {"initial": size()}
    a = run_json("cut_a", source, "event", "cut")
    assert type(a["events"]) is int and a["events"] == len(initial)
    disk["cut_a"] = size()
    assert run_json("repeat_a", source, "event", "cut") == a
    applied = root / "applied"
    applied.write_bytes(canonical(a))
    receive("write", source, delta, len(update))

    # Source is quiescent from this point. Discover, transfer, apply and
    # checkpoint the complete interval before making any comparison reads.
    start = time.perf_counter_ns()
    b = run_json("cut_b", source, "event", "cut")
    assert type(b["events"]) is int and b["events"] - a["events"] == len(update)
    since = json.loads(applied.read_bytes())["cut"]
    pending = root / "pending"
    save_start = time.perf_counter_ns()
    pending.write_bytes(canonical(b))
    saved = time.perf_counter_ns()
    pages, events, cursor = [], [], None
    while True:
        label = f"delta_{len(pages)}"
        part = read(label, b["cut"], {"since": since}, cursor)
        # Each changed object contributes exactly one new head here.
        assert all(item["current"] is True for item in part["items"])
        if not pages:
            first_delta = part
        pages.append(stats[label])
        events.extend({"revision_id": item["revision_id"], "body": item["body"]}
                      for item in part["items"])
        cursor = part["next"]
        assert len(events) <= len(update)
        if cursor is None:
            break
    assert len(events) == len(update)
    staged = root / "staged"
    staged.write_bytes(canonical({**packet(), "events": events}))
    receive("apply", peer, staged, len(update))
    checkpoint_start = time.perf_counter_ns()
    pending.replace(applied)
    end = time.perf_counter_ns()
    disk["cut_b"] = size()

    replay_start = time.perf_counter_ns()
    exported = run("export", source, "event", "export")
    complete = root / "complete"
    complete.write_bytes(exported)
    receive("replay", full, complete, b["events"])
    replay_end = time.perf_counter_ns()

    # Compare against generated events, independent of the sender's output.
    assert canonical(json.loads(exported)) == canonical(packet(*sorted(initial + update, key=revision)))
    assert staged.read_bytes() == canonical(packet(*sorted(update, key=revision)))
    assert json.loads(applied.read_bytes()) == b
    for store in (peer, full):
        assert run("verify_" + store.name, store, "event", "export") == exported
    receive("retry", peer, staged, 0)
    assert run("after_retry", peer, "event", "export") == exported
    target = coordinate(initial[0])
    parents = {p for event in initial for p in event["parents"]}

    def check_first(label, query, records):
        result = read(label, a["cut"], query)
        count = len(result["items"])
        assert bool(count) == bool(records)
        assert (result["next"] is None) == (count == len(records))
        expected = [{"revision_id": revision(body), "body": body, "current": revision(body) not in parents}
                    for body in sorted(records, key=revision)[:count]]
        assert canonical(result["items"]) == canonical(expected)
        return count

    check_first("exact", {"exact": target}, [initial[0]])
    later = read("later", b["cut"], {"exact": target})
    assert later["next"] is None and canonical(later["items"]) == canonical([
        {"body": initial[0], "revision_id": target["revision_id"], "current": False}])
    first = check_first("first", "all", initial)
    check_first("missing", {"kind": "example/missing"}, [])
    matches = [event for event in initial if any(edge["to"] == target for edge in event["edges"])]
    links = check_first("incoming", {"incoming": target}, matches)
    assert run_json("check", source, "store", "check")["events"] == b["events"]
    run("backup", source, "store", "backup", root / "backup")
    run("restore", root / "backup", "store", "restore", root / "restored")
    assert run_json("rebuild", source, "store", "rebuild") == {"code": "ok"}
    for store in (source, root / "restored"):
        assert run("verify_" + store.name, store, "event", "export") == exported
        # A new capture could silently recreate a missing final boundary.
        retained = read("saved_" + store.name, b["cut"], {"since": a["cut"]}, store=store)
        assert canonical(retained) == canonical(first_delta)
        assert run_json("cut_" + store.name, store, "event", "cut") == b
    return dict(operations=stats, disk_bytes=disk, matches=len(matches),
                first_returned=first, incoming_returned=links,
                events=[a["events"], len(update)], pages=len(pages), packet_bytes=staged.stat().st_size,
                response_bytes=sum(page["stdout_bytes"] for page in pages),
                page_ms=round(sum(page["ms"] for page in pages), 3),
                checkpoint_ms=round((saved - save_start + end - checkpoint_start) / 1e6, 3),
                catch_up_ms=round((end - start) / 1e6, 3),
                replay_ms=round((replay_end - replay_start) / 1e6, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=ROOT / "target/release/trail")
    for name, default in (("agents", 1000), ("shared", None), ("updates", None), ("depth", 1),
                          ("limit", 32), ("max-bytes", 32768), ("runs", 4)):
        parser.add_argument("--" + name, type=int, default=default)
    args = parser.parse_args()
    if args.shared is None:
        args.shared = args.agents
    if args.updates is None:
        args.updates = min(1, args.shared)
    if not __debug__ or sys.platform not in ("darwin", "linux"):
        parser.error("Use Python with assertions on macOS or Linux")
    if (min(args.agents, args.depth, args.runs, args.limit, args.max_bytes) < 1
            or not 0 <= args.updates <= args.shared <= args.agents):
        parser.error("Use positive sizes and 0 <= updates <= shared <= agents")
    binary = args.bin.resolve(strict=True)
    data = workload(args.agents, args.shared, args.updates, args.depth)
    runs = []
    for _ in range(args.runs):
        with tempfile.TemporaryDirectory(prefix="trail-pages-") as tmp:
            sample = trial(binary, Path(tmp), data, args.limit, args.max_bytes)
            assert sample["matches"] == args.shared * args.depth
            runs.append(sample)
    print(json.dumps({
        "host": platform.platform(), "python": platform.python_version(),
        "source_sha256": source_digest(), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "shape": {k: v for k, v in vars(args).items() if k != "bin"}, "runs": runs,
    }, indent=2))
