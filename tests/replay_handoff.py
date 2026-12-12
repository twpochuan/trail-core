"""Compare one approved handoff with a fresh CLI store and the independent reader."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from git_environment import isolate_git
from handoff_compare import assert_same, load_observation

ROOT = Path(__file__).resolve().parents[1]


def run(argv, *, data=None):
    return subprocess.run(argv, input=data, stdout=subprocess.PIPE, check=True).stdout


def revision_args(coord):
    return [coord["origin_store_id"], coord["object_ulid"], "--rev", coord["revision_id"]]


def observe(args, work):
    # Freeze only the explicitly supplied public inputs before either reading.
    packet, shared = work / "events.json", work / "decision.json"
    packet.write_bytes((args.record / packet.name).read_bytes())
    shared.write_bytes((args.record / shared.name).read_bytes())
    record = load_observation(args.record / "observation.json")
    inputs = {k: record[k] for k in ("repo_id", "binding_commit", "comparison_commit")}
    inputs["git_source"] = record.get("git_source", "Separately retained local Git repository")
    inputs["packet_sha256"] = hashlib.sha256(packet.read_bytes()).hexdigest()
    options = ["--git", args.git, "--repo", args.repo, "--repo-id", inputs["repo_id"],
               "--binding", inputs["binding_commit"], "--at", inputs["comparison_commit"]]
    cli = [args.bin, "--store", work / "store", *options, "--"]
    run([*cli, "init"])
    run([*cli, "event", "import", packet])
    reconstructed = json.loads(run([sys.executable, "-B", ROOT / "tools/read_handoff.py",
                                    "--packet", packet, "--coordinate", shared, *options]))
    # With no current pins neither report needs to walk the comparison commit.
    comparison = inputs["comparison_commit"]
    kind = run([args.git, "--no-lazy-fetch", "--no-replace-objects", "-C", args.repo,
                "cat-file", "--batch-check=%(objecttype)"], data=(comparison + "\n").encode())
    if kind.strip() != b"commit":
        raise ValueError(f"commit_unavailable comparing {comparison}")
    decision = json.loads(shared.read_bytes())
    body = json.loads(run([*cli, "event", "get", *revision_args(decision)]))
    report = json.loads(run([*cli, "brief", "check", "--coordinate", shared]))
    passages = []
    for row in report["evidence"]:
        status = row["result"]["status"]
        if status in ("commit_unavailable", "object_unavailable"):
            raise ValueError(f"{status} comparing {comparison}")
        anchor = {"target": row["target"], "at": row["at"]}
        raw = run([*cli, "brief", "open", "-"], data=json.dumps(anchor).encode())
        passages.append({"reporting_head": row["reporting_head"], "evidence": row["evidence"],
                         **anchor, "bytes_hex": raw.hex()})
    observed = {"decision": {"coordinate": decision, "body": body},
                "report": report, "passages": passages}
    assert_same(observed, reconstructed)
    return {"inputs": inputs, "observed": observed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--git", default="git")
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--record", required=True, type=Path, help="Approved handoff directory")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--save", type=Path, help="Write a new observation after both readings agree")
    action.add_argument("--verify", type=Path, help="Compare with a previously saved observation")
    args = parser.parse_args()
    try:
        isolate_git(args.git)
        with tempfile.TemporaryDirectory(prefix="trail-observe-") as temp:
            result = observe(args, Path(temp))
        if args.save:
            with args.save.open("x", encoding="utf-8") as output:
                json.dump(result, output, indent=2)
                output.write("\n")
        else:
            saved = load_observation(args.verify)
            if saved["inputs"] != result["inputs"]:
                raise ValueError("Handoff packet or Git inputs changed")
            assert_same(saved["observed"], result["observed"])
    except (OSError, ValueError, KeyError, TypeError, AssertionError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Cannot replay handoff: {exc}\n")
