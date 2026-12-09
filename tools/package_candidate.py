"""Build a local arm64 macOS candidate from a clean, committed source snapshot."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tarfile
import tempfile


TARGET = "aarch64-apple-darwin"
ARCHIVE = f"trail-{TARGET}.tar.gz"


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def text(command, cwd=None):
    return subprocess.check_output(command, cwd=cwd, text=True).strip()


def dependencies(binary):
    lines = text(["/usr/bin/otool", "-L", binary]).splitlines()[1:]
    libraries = [line.strip().split(" (compatibility version", 1)[0] for line in lines]
    if not libraries:
        raise ValueError("Could not inspect Mach-O dependencies")
    for library in libraries:
        name = Path(library).name.lower()
        if (not library.startswith(("/usr/lib/", "/System/Library/")) or
                any(term in name for term in ("sqlite", "libc++", "libstdc++", "liblean", "lean.framework"))):
            raise ValueError(f"Unexpected runtime dependency: {library}")
    return libraries


def pack(binary, archive):
    member = tarfile.TarInfo("trail")
    member.size = binary.stat().st_size
    member.mode = 0o755
    with archive.open("xb") as output, gzip.GzipFile(fileobj=output, filename="", mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar, binary.open("rb") as stream:
            tar.addfile(member, stream)


def build(args):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("Build this candidate on native macOS arm64")
    source = args.source.resolve(strict=True)
    git = [args.git, "--no-lazy-fetch", "--no-replace-objects", "-C", source]
    version = text([args.git, "--no-lazy-fetch", "--version"])
    commit = text([*git, "rev-parse", "--verify", "HEAD"])
    if commit != args.commit or text([*git, "status", "--porcelain=v1", "--untracked-files=all"]):
        raise ValueError("The source must be a clean checkout at the full requested commit ID")
    tree = text([*git, "rev-parse", "--verify", f"{commit}^{{tree}}"])
    dest = args.out.absolute()
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ValueError("Choose a new or empty output directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="trail-native-build-") as temp:
        work = Path(temp)
        snapshot = work / "snapshot.tar"
        with snapshot.open("wb") as output:
            subprocess.run([*git, "archive", "--format=tar", commit], stdout=output, check=True)
        checkout = work / "source"
        checkout.mkdir()
        subprocess.run(["/usr/bin/tar", "-xf", snapshot, "-C", checkout], check=True)
        target_dir = work / "target"
        command = ["cargo", "build", "--release", "--locked", "--target", TARGET, "--bin", "trail"]
        if args.offline:
            command.append("--offline")
        cargo_home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")).absolute()
        sysroot = Path(text(["rustc", "--print", "sysroot"], checkout))
        paths = [(cargo_home, "/cargo"), (sysroot, "/rust-toolchain"), (work, "/trail-build")]
        # Use Cargo's argument separator so a source or toolchain path may contain spaces.
        flags = []
        for path, label in paths:
            for spelling in dict.fromkeys([path, path.resolve()]):
                if spelling.is_absolute():
                    flags.append(f"--remap-path-prefix={spelling}={label}")
        env = dict(os.environ, CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags), CARGO_TARGET_DIR=str(target_dir))
        subprocess.run(command, cwd=checkout, env=env, check=True)
        binary = target_dir / TARGET / "release" / "trail"
        data = binary.read_bytes()
        if any(os.fsencode(str(path) + os.sep) in data for path in [Path.home(), cargo_home, sysroot, work]):
            raise ValueError("A local build path remains in the packaged binary")
        arch = text(["/usr/bin/lipo", "-archs", binary])
        description = text(["/usr/bin/file", "-b", binary])
        if arch != "arm64" or "Mach-O 64-bit executable arm64" not in description:
            raise ValueError(f"Unexpected executable format: {description}, architectures: {arch}")
        libraries = dependencies(binary)
        with tempfile.TemporaryDirectory(prefix=".trail-candidate-", dir=dest.parent) as staging:
            output = Path(staging) / "candidate"
            output.mkdir()
            archive = output / ARCHIVE
            pack(binary, archive)
            manifest = {
                "format": "trail-core/native-candidate/1",
                "target": TARGET,
                "source": {
                    "commit": commit, "tree": tree, "archive_sha256": digest(snapshot),
                    "lockfile_sha256": digest(checkout / "Cargo.lock"),
                    "packager_sha256": digest(Path(__file__)),
                },
                "artifact": {"name": ARCHIVE, "sha256": digest(archive), "bytes": archive.stat().st_size},
                "binary": {
                    "name": "trail", "sha256": digest(binary), "bytes": binary.stat().st_size,
                    "architecture": arch, "file": description, "dependencies": libraries,
                },
                "builder": {
                    "system": platform.system(), "machine": platform.machine(),
                    "os_version": platform.mac_ver()[0], "rustc": text(["rustc", "-vV"], checkout),
                    "cargo": text(["cargo", "--version"], checkout), "git": version, "no_lazy_fetch": True,
                },
            }
            (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            output.rename(dest)
    print(dest / ARCHIVE)
    print(dest / "manifest.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--git", default=os.environ.get("TRAIL_GIT", "git"))
    parser.add_argument("--offline", action="store_true", help="Use the local locked Cargo dependency cache")
    build(parser.parse_args())
