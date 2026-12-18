"""Check a native archive against its source and run the relocated executable."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_members(archive, exe):
    expected = {exe, "LICENSE"}
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as package:
            if len(package.namelist()) != 2 or set(package.namelist()) != expected:
                raise ValueError("Unexpected archive members")
            return {name: package.read(name) for name in expected}
    with tarfile.open(archive, "r:gz") as package:
        members = package.getmembers()
        if (len(members) != 2 or {m.name for m in members} != expected
                or not all(m.isreg() for m in members) or not package.getmember(exe).mode & 0o100):
            raise ValueError("Expected LICENSE and a regular executable")
        return {name: package.extractfile(name).read() for name in expected}


def receive(args, root):
    report = json.loads(args.manifest.read_bytes())
    source = report["source"]
    if (source["commit"] != args.source_commit
            or digest(args.source_archive.read_bytes()) != source["archive_sha256"]):
        raise ValueError("Source identity differs from manifest")
    with tarfile.open(args.source_archive, "r:") as snapshot:
        if (snapshot.pax_headers.get("comment") != args.source_commit
                or digest(snapshot.extractfile("Cargo.lock").read()) != source["lockfile_sha256"]):
            raise ValueError("Unexpected source archive or Cargo.lock")
        channel = tomllib.load(snapshot.extractfile("rust-toolchain.toml"))["toolchain"]["channel"]
        if f"release: {channel}" not in report["builder"]["rustc"].splitlines():
            raise ValueError(f"Manifest compiler differs from the source pin for Rust {channel}")
        license_text = snapshot.extractfile("LICENSE").read()
    windows = os.name == "nt"
    exe = "trail.exe" if windows else "trail"
    extension = ".zip" if windows else ".tar.gz"
    archive = report["artifact"]
    if (archive["name"] != f"trail-{report['target']}{extension}" or args.archive.name != archive["name"]
            or args.archive.stat().st_size != archive["bytes"] or digest(args.archive.read_bytes()) != archive["sha256"]):
        raise ValueError("Archive identity differs from manifest")
    members = read_members(args.archive, exe)
    binary = report["binary"]
    if (members["LICENSE"] != license_text or binary["name"] != exe
            or len(members[exe]) != binary["bytes"] or digest(members[exe]) != binary["sha256"]):
        raise ValueError("Packaged license or executable differs")
    unpacked = root / "unpacked"
    unpacked.mkdir()
    for name, content in members.items():
        (unpacked / name).write_bytes(content)
    (unpacked / exe).chmod(0o755)
    moved = root / "relocated candidate"
    unpacked.rename(moved)
    # The executable runs from a fresh directory with no developer tools on PATH.
    env = dict(os.environ, PATH="", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONOPTIMIZE", None)
    env.pop("TRAIL_JUNIT_DIR", None)
    subprocess.run([moved / exe, "--help"], cwd=root, env=env, check=True)
    tests = Path(__file__).resolve().parent
    for group in ("packet", "cas"):
        subprocess.run([sys.executable, "-B", tests / "store_exchange.py", "--group", group,
                        "--bin", moved / exe], cwd=root, env=env, check=True)
    if args.repo:
        git = shutil.which(args.git)
        if not git:
            raise ValueError("Cannot locate the requested Git executable")
        subprocess.run([sys.executable, "-B", tests / "real_handoff.py", "--bin", moved / exe,
                        "--repo", args.repo.resolve(), "--git", git], cwd=root, env=env, check=True)
    print(f"PASS relocated {report['target']} candidate")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("archive", "manifest", "source-archive"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--repo", type=Path, help="Also check the historical Git handoff in this checkout")
    parser.add_argument("--git", default="git")
    with tempfile.TemporaryDirectory(prefix="trail-native-receiver-") as directory:
        receive(parser.parse_args(), Path(directory))
