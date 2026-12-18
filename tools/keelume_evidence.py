"""Bind a complete Linux x64 batch at its producer, or pass the originals to Keelume."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re


# Keep the two original check IDs. Only shards from this one host may complement each other.
SUITES = {
    "wire": "wire_linux_x64",
    "history": "history_linux_x64",
    **dict.fromkeys((
        "identity", "store_exchange", "history_reads", "event_pages", "event_changes",
        "reconstruction", "recovery", "git_cases", "brief_cases", "real_handoff",
        "interruptions", "git_exchange",
    ), "suite_linux_x64"),
}


def bind(directory, tested):
    inputs = []
    for suite, check in SUITES.items():
        report = directory / f"{suite}.xml"
        digest = hashlib.sha256(report.read_bytes()).hexdigest()
        if report.with_suffix(".sha256").read_bytes() != (digest + "\n").encode():
            raise ValueError(f"Producer digest mismatch for {report.name}")
        print(digest, report.name)
        inputs.append({"check_id": check, "raw_sha256": digest})
    data = {"schema_version": 1, "commit_sha": tested, "inputs": inputs}
    with (directory / "map.json").open("xb") as output:
        output.write(json.dumps(data).encode() + b"\n")
    print(hashlib.sha256((directory / "map.json").read_bytes()).hexdigest(), "map.json")


def check(directory, base, tested):
    # Keelume verifies the original map against the candidate and the multiset of inputs.
    command = ["keelume", "check", "--base", base, "--head", tested, "--format", "json",
               "--evidence-map", str(directory / "map.json")]
    for suite, source in SUITES.items():
        command.extend(["--evidence", f"{source}={directory / (suite + '.xml')}"])
    os.execvp(command[0], command)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("bind", "check"):
        command = commands.add_parser(action)
        if action == "check":
            command.add_argument("base")
        command.add_argument("tested")
        command.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        if not re.fullmatch("[0-9a-f]{40}", args.tested):
            raise ValueError("Use the full tested commit ID")
        if args.action == "bind":
            if {p.name for p in args.directory.iterdir()} != {
                f"{name}.{ext}" for name in SUITES for ext in ("xml", "sha256")
            }:
                raise ValueError("Expected the complete Linux x64 report set and producer digests")
            bind(args.directory, args.tested)
        else:
            if not re.fullmatch("[0-9a-f]{40}", args.base) or args.base == args.tested:
                raise ValueError("Use a distinct full baseline commit ID")
            expected = {f"{name}.xml" for name in SUITES} | {"map.json"}
            if {p.name for p in args.directory.iterdir()} != expected:
                raise ValueError("Expected only the original Linux x64 reports and map")
            check(args.directory, args.base, args.tested)
    except (OSError, ValueError) as error:
        parser.exit(3, f"Evidence unavailable: {error}\n")
