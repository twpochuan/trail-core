"""Measure shared evidence and simultaneous readers and retries on disposable stores."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import platform
import sys
import tempfile
from threading import Barrier

from measure_workload import ROOT, canonical, coordinate, fixture, measure, packet, revision, source_digest


def workload(agents, shared, updates, depth):
    template = fixture("D1")

    def record(key, actor, text, parent=None, cites=()):
        return {**template, "kind": "example/record", "text": text,
                "object": {**template["object"], "object_ulid": f"{key:026d}"},
                "origin": {"type": "agent", "actor_id": str(actor)},
                "parents": [revision(parent)] if parent else [],
                "edges": [{"verb": "cites", "to": coordinate(item)} for item in cites]}

    old = record(0, 0, "East")
    new = record(0, 0, "West", old)
    initial, update = [old], [new]
    for i in range(1, agents + 1):
        note = record(2*i-1, i, "Note")
        initial.append(note)
        plan = None
        for _ in range(depth):
            plan = record(2*i, i, "Plan", plan, (old, note) if i <= shared else (note,))
            initial.append(plan)
        if i <= shared and i * updates // shared > (i-1) * updates // shared:
            plan = record(2*i, i, "Plan", plan, (new, note))
            update.append(plan)
    return initial, update


def trial(binary, root, data, readers, writers):
    initial, update = data
    live = root / "live"
    cli = [binary, "--store", live]
    stats = {}

    def run(label, *args, store=live):
        raw, stats[label], _, _ = measure([binary, "--store", store, *args])
        return json.loads(raw)

    run("init", "init")
    for name, records in [("base", initial), ("delta", update)]:
        (root / name).write_bytes(canonical(packet(*records)))
    inserted = run("initial", "event", "import", root / "base")
    assert canonical(inserted) == canonical({"inserted": len(initial)})
    before = run("before", "event", "export")
    assert before == packet(*sorted(initial, key=revision))
    delta = ["event", "import", root / "delta"]
    commands = [["event", "export"]] * readers + [delta] * writers
    start = Barrier(len(commands), timeout=30)
    with ThreadPoolExecutor(max_workers=len(commands)) as pool:
        jobs = [pool.submit(measure, [*cli, *args], start) for args in commands]
        samples = [job.result() for job in jobs]
    assert canonical(run("retry", *delta)) == canonical({"inserted": 0})
    after = run("after", "event", "export")
    assert after == packet(*sorted(initial + update, key=revision))
    counts = sorted(json.loads(row[0])["inserted"] for row in samples[readers:])
    assert canonical(counts) == canonical([0] * (writers - 1) + [len(update)])
    for i, (raw, metrics, _, _) in enumerate(samples):
        reply = json.loads(raw)
        if i < readers:
            assert reply in (before, after)
            stats[f"reader_{i}"] = dict(metrics, events=len(reply["events"]))
        else:
            stats[f"writer_{i-readers}"] = dict(metrics, inserted=reply["inserted"])
    overlap = min(row[3] for row in samples) - max(row[2] for row in samples)

    def incoming(label, target):
        key = target["object"]
        args = [key["origin_store_id"], key["object_ulid"]]
        rows = run(label, "event", "incoming", *args, "--rev", revision(target))
        stats[label].update(rows=len(rows), heads=sum(r["current"] for r in rows))
        return rows

    targets = {"original": initial[0], "corrected": update[0], "first_note": initial[1]}
    if len(update) > 1:
        note = update[1]["edges"][1]["to"]
        targets["changed_note"] = next(b for b in initial if b["object"]["object_ulid"] == note["object_ulid"])
    old = initial[0]
    key = old["object"]
    assert run("exact", "event", "get", key["origin_store_id"], key["object_ulid"],
               "--rev", revision(old)) == old
    links = {name: incoming(name, body) for name, body in targets.items()}
    parents = {p for b in initial + update for p in b["parents"]}
    for label, target in targets.items():
        pin = coordinate(target)
        expected = sorted((coordinate(b) for b in initial + update
                           if any(e["to"] == pin for e in b["edges"])),
                          key=lambda c: (c["object_ulid"], c["revision_id"]))
        assert canonical(links[label]) == canonical([
            {"verb": "cites", "source": c, "to": pin, "current": c["revision_id"] not in parents}
            for c in expected
        ])
    assert run("check", "store", "check")["events"] == len(initial) + len(update)
    run("backup", "store", "backup", root / "snapshot")
    run("restore", "store", "restore", root / "copy", store=root / "snapshot")
    run("rebuild", "store", "rebuild")
    for name, body in targets.items():
        assert canonical(incoming("rebuilt_" + name, body)) == canonical(links[name])
    assert run("restored", "event", "export", store=root / "copy") == after
    return dict(operations=stats, disk_bytes=sum(p.stat().st_size for p in live.iterdir()),
                overlap_ms=round(max(0, overlap) / 1e6, 3) if len(commands) > 1 else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=ROOT / "target/release/trail")
    for field, default in (("agents", 1000), ("shared", None), ("updates", None), ("depth", 1),
                           ("readers", 0), ("writers", 1), ("runs", 4)):
        parser.add_argument("--" + field, type=int, default=default)
    args = parser.parse_args()
    if args.shared is None:
        args.shared = args.agents
    if args.updates is None:
        args.updates = args.shared // 10
    if not __debug__ or sys.platform not in ("darwin", "linux"):
        parser.error("Use Python with assertions on macOS or Linux")
    if (min(args.agents, args.depth, args.writers, args.runs) < 1 or args.readers < 0
            or not 0 <= args.updates <= args.shared <= args.agents):
        parser.error("Use positive sizes, nonnegative readers and 0 <= updates <= shared <= agents")
    args.bin = args.bin.resolve(strict=True)
    data = workload(args.agents, args.shared, args.updates, args.depth)
    runs = []
    for _ in range(args.runs):
        with tempfile.TemporaryDirectory(prefix="trail-agents-") as tmp:
            sample = trial(args.bin, Path(tmp), data, args.readers, args.writers)
            original = sample["operations"]["original"]
            assert original["rows"] == args.shared * args.depth
            assert original["heads"] == args.shared - args.updates
            assert sample["operations"]["corrected"]["heads"] == args.updates
            runs.append(sample)
    print(json.dumps({
        "host": platform.platform(), "python": platform.python_version(),
        "source_sha256": source_digest(), "binary_sha256": hashlib.sha256(args.bin.read_bytes()).hexdigest(),
        "shape": {k: v for k, v in vars(args).items() if k != "bin"},
        "packet_bytes": [len(canonical(packet(*events))) for events in data],
        "runs": runs,
    }, indent=2))
