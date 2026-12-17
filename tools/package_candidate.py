"""Build and smoke-test a native candidate from a clean, committed source snapshot."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile
import zipfile

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


TARGETS = ("aarch64-apple-darwin", "x86_64-unknown-linux-gnu",
           "aarch64-unknown-linux-gnu", "x86_64-pc-windows-msvc")


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def text(command, cwd=None, *, env=None):
    return subprocess.check_output(command, cwd=cwd, encoding="utf-8", env=env).strip()


def build_toolchain(checkout):
    with (checkout / "rust-toolchain.toml").open("rb") as source:
        channel = tomllib.load(source)["toolchain"]["channel"]
    # Keep inherited Cargo settings and wrappers from redirecting the compiler.
    env = dict(os.environ, RUSTUP_TOOLCHAIN=channel, RUSTC_WRAPPER="", RUSTC_WORKSPACE_WRAPPER="")
    env.pop("CARGO_BUILD_RUSTC", None)
    env["RUSTC"] = text(["rustup", "which", "rustc"], checkout, env=env)
    compiler = text([env["RUSTC"], "-vV"], checkout, env=env)
    if f"release: {channel}" not in compiler.splitlines():
        raise ValueError(f"rust-toolchain.toml requires Rust {channel}, got {compiler}")
    # rustup supplies the runtime library path for tools such as rust-objcopy on macOS.
    return env, compiler, ["rustup", "run", channel, "cargo"]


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


def pack(binary, license_file, archive):
    files = [(binary, 0o755), (license_file, 0o644)]
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive, "x") as package:
            for path, mode in files:
                member = zipfile.ZipInfo(path.name)
                member.external_attr = mode << 16
                package.writestr(member, path.read_bytes(), zipfile.ZIP_DEFLATED)
        return
    with archive.open("xb") as output, gzip.GzipFile(fileobj=output, filename="", mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as package:
            for path, mode in files:
                member = tarfile.TarInfo(path.name)
                member.size = path.stat().st_size
                member.mode = mode
                with path.open("rb") as stream:
                    package.addfile(member, stream)


def build(args):
    source = args.source.resolve(strict=True)
    git = [args.git, "--no-lazy-fetch", "--no-replace-objects", "-C", source]
    # Use the same checkout for verification and archiving, including inside Git hooks.
    git_env = os.environ.copy()
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                 "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                 "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
                 "GIT_PREFIX", "GIT_INTERNAL_SUPER_PREFIX", "GIT_NAMESPACE",
                 "GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"):
        git_env.pop(name, None)
    version = text([*git, "--version"], env=git_env)
    commit = text([*git, "rev-parse", "--verify", "HEAD"], env=git_env)
    if commit != args.commit or text([*git, "status", "--porcelain=v1", "--untracked-files=all"], env=git_env):
        raise ValueError("The source must be a clean checkout at the full requested commit ID")
    tree = text([*git, "rev-parse", "--verify", f"{commit}^{{tree}}"], env=git_env)
    dest = args.out.absolute()
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ValueError("Choose a new or empty output directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="trail-native-build-") as temp:
        work = Path(temp)
        snapshot = work / "snapshot.tar"
        with snapshot.open("wb") as output:
            subprocess.run([*git, "archive", "--format=tar", commit], stdout=output, check=True, env=git_env)
        checkout = work / "source"
        checkout.mkdir()
        with snapshot.open("rb") as archive_input:
            subprocess.run(["tar", "-xf", "-"], stdin=archive_input, cwd=checkout, check=True)
        target_dir = work / "target"
        env, compiler, cargo = build_toolchain(checkout)
        target = next(line[6:] for line in compiler.splitlines() if line.startswith("host: "))
        if target not in TARGETS or (args.target and target != args.target):
            raise ValueError(f"Unsupported or unexpected native Rust host: {target}")
        windows = target.endswith("-msvc")
        exe = "trail.exe" if windows else "trail"
        archive_name = f"trail-{target}" + (".zip" if windows else ".tar.gz")
        command = [*cargo, "build", "--release", "--locked", "--target", target, "--bin", "trail"]
        if args.offline:
            command.append("--offline")
        cargo_home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")).absolute()
        sysroot = Path(text([env["RUSTC"], "--print", "sysroot"], checkout, env=env))
        paths = [(cargo_home, "/cargo"), (sysroot, "/rust-toolchain"), (work, "/trail-build")]
        # Use Cargo's argument separator so a source or toolchain path may contain spaces.
        flags = []
        for path, label in paths:
            for spelling in dict.fromkeys([path, path.resolve()]):
                if spelling.is_absolute():
                    flags.append(f"--remap-path-prefix={spelling}={label}")
        if windows:
            # MSVC also writes the PDB location into the PE debug directory.
            flags.append("-Clink-arg=/PDBALTPATH:%_PDB%")
        env.update(CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags), CARGO_TARGET_DIR=str(target_dir))
        subprocess.run(command, cwd=checkout, env=env, check=True)
        binary = target_dir / target / "release" / exe
        data = binary.read_bytes()
        for path in (Path.home(), source, cargo_home, sysroot, work):
            for spelling in (str(path) + os.sep, str(path.resolve()) + os.sep, path.as_posix() + "/"):
                if any(spelling.encode(enc) in data for enc in ("utf-8", "utf-16-le")):
                    raise ValueError("A local build path remains in the packaged binary")
        info = {"name": exe, "sha256": digest(binary), "bytes": len(data), "architecture": target.split("-")[0]}
        if target == "aarch64-apple-darwin":
            if text(["/usr/bin/lipo", "-archs", binary]) != "arm64":
                raise ValueError("Unexpected Mach-O architecture")
            info.update(file=text(["/usr/bin/file", "-b", binary]), dependencies=dependencies(binary))
        with tempfile.TemporaryDirectory(prefix=".trail-candidate-", dir=dest.parent) as staging:
            output = Path(staging) / "candidate"
            output.mkdir()
            archive = output / archive_name
            pack(binary, checkout / "LICENSE", archive)
            manifest = {
                "format": "trail-core/native-candidate/1",
                "target": target,
                "source": {
                    "commit": commit, "tree": tree, "archive_sha256": digest(snapshot),
                    "lockfile_sha256": digest(checkout / "Cargo.lock"),
                    "packager_sha256": digest(Path(__file__)),
                },
                "artifact": {"name": archive_name, "sha256": digest(archive), "bytes": archive.stat().st_size},
                "binary": info,
                "builder": {
                    "system": platform.system(), "machine": platform.machine(),
                    "os_version": platform.release(), "rustc": compiler,
                    "cargo": text([*cargo, "--version"], checkout, env=env),
                    "git": version, "no_lazy_fetch": True,
                },
            }
            (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            subprocess.run([sys.executable, "-B", checkout / "tests/native_candidate.py", "--archive", archive,
                            "--manifest", output / "manifest.json", "--source-archive", snapshot,
                            "--source-commit", commit], check=True)
            if dest.exists():
                dest.rmdir()
            output.rename(dest)
    print(dest / archive_name)
    print(dest / "manifest.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--target", choices=TARGETS, help="Require the native compiler to match this target")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--git", default=os.environ.get("TRAIL_GIT", "git"))
    parser.add_argument("--offline", action="store_true", help="Use the local locked Cargo dependency cache")
    build(parser.parse_args())
