"""Inspect a staged macOS arm64 archive and exercise the unpacked receiving client."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = "aarch64-apple-darwin"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def output(argv, env=None):
    result = subprocess.run(argv, capture_output=True, env=env)
    if result.returncode:
        raise ValueError(f"{argv[0]} failed ({result.returncode}): "
                         + (result.stdout + result.stderr).decode(errors="replace"))
    return result.stdout.decode().strip()


def unpack(args, working):
    report = json.loads(args.manifest.read_bytes())
    require(platform.system() == "Darwin" and platform.machine() == "arm64",
            "The native check requires macOS arm64")
    require(report["target"] == TARGET and report["builder"]["system"] == "Darwin"
            and report["builder"]["machine"] == "arm64", "The declared builder/target differs")
    source = report["source"]
    require(re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", args.source_commit)
            and source["commit"] == args.source_commit, "Unexpected source commit")
    require(digest(args.source_archive) == source["archive_sha256"], "Source archive digest differs")
    with tarfile.open(args.source_archive, "r:") as inputs:
        require(inputs.pax_headers.get("comment") == args.source_commit, "Git archive commit differs")
        lock = inputs.extractfile("Cargo.lock").read()
        require(hashlib.sha256(lock).hexdigest() == source["lockfile_sha256"], "Cargo.lock differs")
        for name in ("observation.json", "events.json", "decision.json"):
            original = inputs.extractfile("fixtures/git-handoff/" + name).read()
            require(original == (args.record / name).read_bytes(), "Handoff fixture differs: " + name)
    require(digest(ROOT / "tools/package_candidate.py") == source["packager_sha256"],
            "Packager digest differs from the selected packaging procedure")
    archive = report["artifact"]
    require(archive["name"] == f"trail-{TARGET}.tar.gz" and args.archive.name == archive["name"],
            "Candidate artifact name differs")
    require(digest(args.archive) == archive["sha256"] and args.archive.stat().st_size == archive["bytes"],
            "Archive bytes differ")
    binary = working / "trail"
    with tarfile.open(args.archive, "r:gz") as wrapped:
        members = wrapped.getmembers()
        require(len(members) == 1 and members[0].isreg() and members[0].name == "trail"
                and members[0].mode & 0o100, "Expected one executable trail member")
        with binary.open("xb") as out:
            shutil.copyfileobj(wrapped.extractfile(members[0]), out)
        binary.chmod(members[0].mode & 0o777)
    info = report["binary"]
    require(info["name"] == "trail" and info["architecture"] == "arm64"
            and binary.stat().st_size == info["bytes"] and digest(binary) == info["sha256"],
            "Unpacked executable differs")
    kind = output(["/usr/bin/file", "-b", binary])
    require("Mach-O 64-bit executable arm64" in kind
            and output(["/usr/bin/lipo", "-archs", binary]) == "arm64", "Unexpected Mach-O architecture")
    deps = [line.strip().split(" (", 1)[0] for line in
            output(["/usr/bin/otool", "-L", binary]).splitlines()[1:]]
    require(deps and sorted(deps) == sorted(info["dependencies"]), "Mach-O dependencies differ")
    for dep in deps:
        require(dep.startswith(("/usr/lib/", "/System/Library/"))
                and not any(name in dep.lower() for name in ("sqlite", "libc++", "libstdc++", "liblean")),
                "Unexpected runtime dependency: " + dep)
    return binary, {"source_commit": source["commit"], "archive_sha256": archive["sha256"],
                    "binary_sha256": info["sha256"], "binary_bytes": info["bytes"],
                    "architecture": info["architecture"], "dependencies": deps}


def smoke(args, working, binary):
    git = shutil.which(args.git)
    require(git, "Could not find the selected Git")
    git = str(Path(git).resolve(strict=True))
    # Keep system directories off PATH as macOS can provide cargo/rustc shims.
    path = working / "runtime-path"
    path.mkdir()
    (path / "git").symlink_to(git)
    env = dict(os.environ, PATH=str(path), TRAIL_GIT=git, PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONOPTIMIZE", None)
    require(all(shutil.which(tool, path=env["PATH"]) is None for tool in ("rustc", "cargo")),
            "A Rust executable was found on the receiving PATH")
    version = output([git, "--no-lazy-fetch", "--version"], env)
    for group in ("packet", "cas"):
        transcript = output([sys.executable, "-B", ROOT / "tests/store_exchange.py", "--group", group,
                             "--bin", binary], env)
        marker = f"PASS store exchange: {group}"
        require(marker in transcript.splitlines(), "Missing receiving result: " + marker)
        print(marker)
    handoff = output([sys.executable, "-B", ROOT / "tests/real_handoff.py", "--bin", binary,
                      "--git", git, "--repo", args.repo, "--record", args.record], env)
    require({"PASS real handoff", "PASS independent real readback"} <= set(handoff.splitlines()),
            "The receiving-side historical comparison is incomplete")
    print(handoff)
    observed = json.loads((args.record / "observation.json").read_bytes())
    decision = json.loads((args.record / "decision.json").read_bytes())
    return {"git": version, "rust_tools_on_path": [], "exchange": "identical packet after reopen",
            "cas": ["generation_conflict", "ok"], "winning_receipt_replay": "identical",
            "decision": decision, "review": observed["review"], "comparison_commit": observed["comparison_commit"],
            "passage_sha256": hashlib.sha256(bytes.fromhex(observed["passage_hex"])).hexdigest()}


def check_settings():
    path = ROOT / ".github/workflows/native-candidates.yml"
    text = path.read_text()
    trigger = re.search(r"(?ms)^on:[ \t]*\n(.*?)(?=^\S|\Z)", text)
    require(trigger and re.findall(r"(?m)^  ([\w-]+):", trigger.group(1)) == ["workflow_dispatch"],
            "Native packaging must run only on manual dispatch")
    for field in ("actions/checkout@", "persist-credentials: false", "contents: read",
                  "ref: ${{ needs.select.outputs.source_commit }}", "runs-on: ${{ matrix.runner }}",
                  "cargo build --release --locked --target ${{ matrix.target }}",
                  "tools/package_candidate.py", "Run the unpacked executable",
                  "actions/upload-artifact@", "path: ${{ runner.temp }}/package/${{ matrix.archive }}"):
        require(field in text, "Missing native workflow setting: " + field)
    for runner, target, ext in (("macos-15", "aarch64-apple-darwin", ".tar.gz"),
                                ("ubuntu-24.04", "x86_64-unknown-linux-gnu", ".tar.gz"),
                                ("windows-2022", "x86_64-pc-windows-msvc", ".zip")):
        blocks = re.split(r"(?m)^\s*-\s+runner:\s*", text)
        require(any(b.splitlines()[0].strip() == runner and "target: " + target in b
                    and "trail-" + target + ext in b for b in blocks[1:]),
                "Missing target and archive on its native runner: " + target)
    print("PASS native platform settings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=["macos", "smoke", "settings", "all"], default="all")
    for option in ("archive", "manifest", "source-archive", "repo"):
        parser.add_argument("--" + option, type=Path)
    parser.add_argument("--source-commit")
    parser.add_argument("--git", default="git")
    parser.add_argument("--record", type=Path, default=ROOT / "fixtures/git-handoff")
    args = parser.parse_args()
    if args.group in ("settings", "all"):
        check_settings()
    if args.group == "settings":
        return
    if not all((args.manifest, args.archive, args.source_commit, args.source_archive)):
        parser.error("macOS checks require --manifest, --archive, --source-commit and --source-archive")
    if args.group in ("smoke", "all") and not args.repo:
        parser.error("receiving smoke requires --repo")
    with tempfile.TemporaryDirectory(prefix="trail-native-receiver-") as temp:
        working = Path(temp)
        binary, observed = unpack(args, working)
        print("PASS native macOS identity")
        if args.group in ("smoke", "all"):
            observed.update(smoke(args, working, binary))
            print("PASS native receiving smoke")
        print(json.dumps(observed, sort_keys=True))


if __name__ == "__main__":
    main()
