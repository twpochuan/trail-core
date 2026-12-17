"""Measure the CLI on mixed histories or vary review counts at a fixed event count."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from threading import Barrier
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from git_environment import isolate_git
from store_exchange import canonical, coordinate, fixture, packet, revision


def source_digest():
    files = ["Cargo.toml", "Cargo.lock", "rust-toolchain.toml"]
    for pattern in ("src/**/*.rs", "crates/*/src/**/*.rs", "crates/*/Cargo.toml"):
        files.extend(p.relative_to(ROOT).as_posix() for p in ROOT.glob(pattern))
    manifest = {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in files}
    return hashlib.sha256(canonical(manifest)).hexdigest()


def workload(n, reviews=None):
    original = json.loads((ROOT / "fixtures/git-handoff/events.json").read_bytes())
    source = next(e["body"] for e in original["events"] if e["body"]["kind"] == "brief/source")
    events = [source]
    template = fixture("D1")

    def add(text, *parents, edges=(), kind="brief/decision"):
        key = parents[0]["object"] if parents else {
            **template["object"], "object_ulid": f"{len(events):026d}"}
        event = {**template, "object": key, "kind": kind, "text": text, "edges": list(edges),
                 "parents": sorted(map(revision, parents))}
        events.append(event)
        return event

    cite = {"verb": "cites", "to": coordinate(source)}
    if reviews is not None:
        decision = add("Citation", edges=[cite])
        verify = {"verb": "verifies", "to": coordinate(decision)}
        # Keep review IDs stable as unrelated objects are added at the end.
        for i in range(n):
            if i < reviews:
                add(f"Note {i:06d}", edges=[verify], kind="brief/review")
            else:
                add(f"Note {i:06d}")
        delta = packet({**template, "edges": [], "text": "Arrived"})
        return packet(*events), delta, source, None, None, None

    for i in range(n):
        add(f"Unrelated {i}")
    chain, fork = add("Start a chain"), add("Start a branch")
    for i in range(n):
        chain = add(f"Revision {i}", chain)
        fork = add(f"Merge {i}", add("Left", fork), add("Right", fork))
    decisions = [add(f"Citation {i}", edges=[cite]) for i in range(n)]
    verify = {"verb": "verifies", "to": coordinate(decisions[0])}
    for i in range(n):
        add(f"Review {i}", edges=[verify], kind="brief/review")
    missing = add("Missing editions", edges=[
        {"verb": "cites", "to": {**coordinate(source), "revision_id": f"sha256:{i:064x}"}}
        for i in range(n)])
    full = packet(*events)
    delta = packet(*(add(f"Arrived {i}") for i in range(n)))
    return full, delta, source, chain, fork, missing


def measure(command, sync=None):
    # A file lets wait4 collect each specific child without filling an unread pipe.
    with tempfile.TemporaryFile() as output:
        if sync:
            sync.wait()
        start = time.perf_counter_ns()
        with subprocess.Popen(command, stdout=output) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            end = time.perf_counter_ns()
            proc.returncode = os.waitstatus_to_exitcode(status)
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode, command)
        output.seek(0)
        data = output.read()
    rss = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    metrics = dict(ms=round((end - start) / 1e6, 3), rss_bytes=rss, stdout_bytes=len(data))
    return data, metrics, start, end


def trial(args, root, workload_data):
    full, delta, source, chain, fork, missing = workload_data
    n, count = args.scale, len(full["events"])
    mixed = chain is not None
    citations, reviews = (n, n) if mixed else (1, args.reviews)
    store, peer = root / "store", root / "peer"
    for directory in store, peer:
        subprocess.run([args.bin, "--store", directory, "init"], stdout=subprocess.DEVNULL, check=True)
    source_packet, update, exported = root / "initial", root / "update", root / "exported"
    source_packet.write_bytes(canonical(full))
    update.write_bytes(canonical(delta))
    record = json.loads((ROOT / "fixtures/git-handoff/observation.json").read_bytes())
    brief = ["--git", args.git, "--repo", ROOT, "--repo-id", record["repo_id"],
             "--binding", record["binding_commit"], "--at", record["comparison_commit"], "brief", "check"]
    stats = {}

    def disk(directory):
        return sum(p.stat().st_size for p in directory.iterdir())

    def run(label, command, field, expected, directory=store):
        data, row, _, _ = measure([args.bin, "--store", directory, *command])
        result = json.loads(data)
        selected = result[field] if field else result
        rows = selected if type(selected) is int else len(selected)
        if rows != expected:
            raise ValueError((label, rows, expected))
        stats[label] = dict(row, count=rows, disk_bytes=disk(directory))
        return data

    run("import", ["event", "import", source_packet], "inserted", count)
    run("resend", ["event", "import", source_packet], "inserted", 0)
    for name, body in (("chain", chain), ("merged", fork)):
        if body is None:
            continue
        key = body["object"]
        data = run(name, ["event", "get", key["origin_store_id"], key["object_ulid"]], None, 1)
        if json.loads(data) != [coordinate(body)]:
            raise ValueError(f"Unexpected {name} head")
    key = source["object"]
    run("incoming", ["event", "incoming", key["origin_store_id"], key["object_ulid"],
                     "--rev", revision(source)], None, citations)
    data = run("path", [*brief, "--path", record["path"]], "evidence", citations + 1)
    report = json.loads(data)
    if len(report["reviews"]) != reviews or any(row["result"]["status"] != "file_changed"
                                                 for row in report["evidence"]):
        raise ValueError("Unexpected Git path report")
    stats["path"].update(reviews=len(report["reviews"]), stdout_sha256=hashlib.sha256(data).hexdigest())
    if missing is not None:
        coord = root / "coordinate"
        coord.write_bytes(canonical(coordinate(missing)))
        run("missing", [*brief, "--coordinate", coord], "unresolved", n)
    exported.write_bytes(run("export", ["event", "export"], "events", count))
    run("replay", ["event", "import", exported], "inserted", count, peer)
    if json.loads(run("rebuild", ["store", "rebuild"], None, 1, peer)) != {"code": "ok"}:
        raise ValueError("Rebuild failed")
    run("check", ["store", "check"], "events", count, peer)
    if subprocess.check_output([args.bin, "--store", peer, "event", "export"]) != exported.read_bytes():
        raise ValueError("Replay and rebuild changed the history")

    if not mixed:
        run("update", ["event", "import", update], "inserted", 1)
        run("update_resend", ["event", "import", update], "inserted", 0)
        run("updated_check", ["store", "check"], "events", count + 1)
        return {"operations": stats}

    commands = [["event", "export"], ["event", "export"], ["event", "import", update]]
    sync = Barrier(len(commands))
    with ThreadPoolExecutor(max_workers=len(commands)) as pool:
        jobs = [pool.submit(measure, [args.bin, "--store", store, *cmd], sync) for cmd in commands]
        samples = [job.result() for job in jobs]
    after = subprocess.check_output([args.bin, "--store", store, "event", "export"])
    if len(json.loads(after)["events"]) != count + n or json.loads(samples[2][0]) != {"inserted": n}:
        raise ValueError("Unexpected writer result")
    for label, (data, row, _, _) in zip(("reader_1", "reader_2", "writer"), samples):
        if label != "writer" and data not in (exported.read_bytes(), after):
            raise ValueError("Reader saw a partial import")
        rows = n if label == "writer" else len(json.loads(data)["events"])
        stats[label] = dict(row, count=rows, disk_bytes=disk(store))
    overlap = min(s[3] for s in samples) - max(s[2] for s in samples)
    return {"operations": stats, "overlap_ms": round(max(0, overlap) / 1e6, 3)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=ROOT / "target/release/trail")
    parser.add_argument("--git", default=os.environ.get("TRAIL_GIT", "git"))
    parser.add_argument("--scale", type=int, default=100)
    parser.add_argument("--reviews", type=int,
                        help="Use one source, one decision and SCALE objects, of which this many are reviews")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.scale < 1 or args.runs < 1 or sys.platform not in ("darwin", "linux"):
        parser.error("Use positive scale and runs on macOS or Linux")
    n = args.scale
    if args.reviews is not None and not 0 <= args.reviews <= n:
        parser.error("Use 0 <= reviews <= scale")
    args.bin = args.bin.resolve(strict=True)
    isolate_git(args.git)
    inputs = workload(n, args.reviews)
    if args.reviews is None:
        shape = dict(unrelated=n, chain_steps=n, merges=n, citations=n, reviews=n, unresolved=n, update=n)
    else:
        shape = dict(unrelated=n - args.reviews, citations=1, reviews=args.reviews, update=1)
    initial = canonical(inputs[0])
    update = canonical(inputs[1])
    runs = []
    for _ in range(args.runs):
        with tempfile.TemporaryDirectory(prefix="trail-measure-") as directory:
            runs.append(trial(args, Path(directory), inputs))
    print(json.dumps({
        "host": platform.platform(), "python": platform.python_version(),
        "git": subprocess.check_output([args.git, "--version"], text=True).strip(),
        "source_sha256": source_digest(), "binary_sha256": hashlib.sha256(args.bin.read_bytes()).hexdigest(),
        "shape": shape,
        "events": len(inputs[0]["events"]), "input_bytes": len(initial),
        "input_sha256": hashlib.sha256(initial).hexdigest(), "update_bytes": len(update),
        "update_sha256": hashlib.sha256(update).hexdigest(), "runs": runs,
    }, indent=2))
