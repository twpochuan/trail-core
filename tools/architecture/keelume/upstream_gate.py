"""Check trail-core with the pinned Keelume rustc collector and reviewed architecture rules."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid


HERE = Path(__file__).resolve().parent


class AuditError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise AuditError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def run(args, *, cwd=None, env=None, log=None):
    result = subprocess.run(list(map(str, args)), cwd=cwd, env=env, capture_output=True)
    if log:
        (log / "stdout").write_bytes(result.stdout)
        (log / "stderr").write_bytes(result.stderr)
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise AuditError(f"{Path(args[0]).name} exited {result.returncode}: {detail[-2400:]}")
    return result.stdout.decode("utf-8")


def compiler_driver(tool, output):
    source = HERE / "engine" / "driver.rs"
    rust = tool["rustVersion"]
    # A missing toolchain is an installation error, not permission to download one.
    require(
        any(
            row.split()[0] == f"{rust}-{tool['host']}"
            for row in run(["rustup", "toolchain", "list"]).splitlines()
        ),
        f"required installed toolchain: {rust}-{tool['host']}",
    )
    sysroot = Path(run(["rustc", "+" + rust, "--print", "sysroot"]).strip())
    compiler = sysroot / "bin/rustc"
    version = run([compiler, "-vV"])
    for key, value in (("release", rust), ("host", tool["host"]), ("commit-hash", tool["rustCommit"])):
        require(f"{key}: {value}" in version.splitlines(), f"compiler {key} mismatch")
    libdir = sysroot / "lib/rustlib" / tool["host"] / "lib"
    require(
        next(libdir.glob("librustc_middle-*.rmeta"), None) is not None,
        "missing pinned rustc-dev component",
    )
    require(
        int(run(["node", "-p", "process.versions.node.split('.')[0]"]).strip()) >= 22,
        "Node.js 22+ required",
    )
    driver = output / "architecture-driver"
    args = [
        compiler,
        "--edition=2024",
        source,
        "-o",
        driver,
        "-C",
        "prefer-dynamic",
        "-C",
        "rpath",
        "-C",
        f"link-arg=-Wl,-rpath,{sysroot}/lib",
    ]
    run(args, env={**os.environ, "RUSTC_BOOTSTRAP": "1"})
    save(
        output / "tool.json",
        {
            "upstreamRevision": tool["revision"],
            "driverSource": sha(source),
            "compiler": sha(compiler),
            "version": version,
            "driver": sha(driver),
        },
    )
    return compiler, driver


def inventory(project, policy, metadata):
    packages = {p["name"]: p for p in metadata["packages"]}
    require(set(packages) == set(policy["packages"]), "workspace package inventory differs from policy")
    files = {project / "Cargo.lock"}
    for pkg, rule in policy["packages"].items():
        directory = (project / rule["directory"]).resolve()
        package = packages[pkg]
        manifest_file = directory / "Cargo.toml"
        require(Path(package["manifest_path"]) == manifest_file, f"manifest path mismatch: {pkg}")
        expected = {(rule["kind"], rule["crate"], str(directory / rule["entry"]))}
        actual = {(kind, t["name"], t["src_path"]) for t in package["targets"] for kind in t["kind"]}
        require(actual == expected, f"Cargo target inventory mismatch: {pkg}")
        require(not package["features"], f"unexpected features: {pkg}")
        files.add(manifest_file)
        files.update(p for p in (directory / "src").rglob("*") if p.is_file())
    require(all(p.resolve().is_relative_to(project) for p in files), "source manifest has an external path")
    return {p.relative_to(project).as_posix(): sha(p) for p in sorted(files)}


def capture(project, output, role, policy, compiler, driver):
    dest = output / role
    dest.mkdir()
    facts = dest / "facts"
    facts.mkdir()
    rust = "+" + policy["tool"]["rustVersion"]
    env = dict(
        os.environ,
        CARGO_TARGET_DIR=str(dest / "target"),
        CARGO_NET_OFFLINE="true",
        RUSTC=str(compiler),
        RUSTC_WORKSPACE_WRAPPER=str(driver),
    )
    env.pop("RUSTC_BOOTSTRAP", None)
    env.pop("RUSTC_WRAPPER", None)
    metadata = json.loads(
        run(
            ["cargo", rust, "metadata", "--offline", "--locked", "--no-deps", "--format-version", "1"],
            cwd=project,
            env=env,
        )
    )
    manifest = inventory(project, policy, metadata)
    save(dest / "sources.json", manifest)
    save(dest / "metadata.json", metadata)
    nonce = uuid.uuid4().hex
    policy_digest = sha(output / "rules.json")
    source_digest = sha(dest / "sources.json")
    env.update(
        KEELUME_ARCH_RUN=nonce,
        KEELUME_ARCH_SOURCE=source_digest,
        KEELUME_ARCH_RULES=policy_digest,
        KEELUME_ARCH_OUTPUT=str(facts),
    )
    options = [
        "--locked",
        "--offline",
        "--workspace",
        "--message-format=json",
        "--bins",
        "--lib",
        "--target",
        policy["tool"]["host"],
    ]
    calls = []
    for cargo_profile in policy["profiles"]:
        args = ["cargo", rust, "check", *(["--release"] if cargo_profile == "release" else []), *options]
        calls.append(args)
        log = dest / cargo_profile
        log.mkdir()
        run(args, cwd=project, env=env, log=log)
    save(
        dest / "invocation.json",
        {
            "nonce": nonce,
            "source": source_digest,
            "rules": policy_digest,
            "args": calls,
            "project": str(project),
        },
    )
    require(inventory(project, policy, metadata) == manifest, "project changed during compilation")
    summary = run(["node", HERE / "evaluate.mjs", output / "rules.json", dest, role])
    print(summary.strip(), flush=True)


def control_checkout(project, output, role):
    copy = output / ("source-" + role)
    copy.mkdir()
    for name in ("Cargo.toml", "Cargo.lock"):
        shutil.copyfile(project / name, copy / name)
    for name in ("src", "crates"):
        shutil.copytree(project / name, copy / name)
    if role == "forbidden":
        target = copy / "src/input.rs"
        line = "fn architecture_control() { let _entry = trail_store::Store::open; }"
    else:
        target = copy / "crates/trail-store/src/events.rs"
        line = "fn architecture_control() { let _entry = crate::refs::resolve_target; }"
    with target.open("a", encoding="utf-8") as handle:
        handle.write("\n#[allow(dead_code)]\n" + line + "\n")
    return copy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", required=True, type=Path, help="trail-core source checkout to check"
    )
    parser.add_argument(
        "--policy-root",
        type=Path,
        default=HERE,
        help="Directory containing the reviewed native.json and matching engine",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New external directory for evidence and build products",
    )
    parser.add_argument(
        "--controls", action="store_true", help="Compile separate deliberately invalid checkouts"
    )
    args = parser.parse_args()
    require(sys.version_info >= (3, 9), "Python 3.9+ required")
    root = args.project.resolve(strict=True)
    policy_root = args.policy_root.resolve(strict=True)
    output = args.output.resolve()
    require(
        not output.is_relative_to(root) and not output.is_relative_to(policy_root),
        "output must be outside both the candidate and the trusted policy directory",
    )
    require(not output.exists(), "output directory must be new")
    output.mkdir(parents=True)
    policy = json.loads((policy_root / "native.json").read_text(encoding="utf-8"))
    require(
        policy["schema"] == 1 and policy["profiles"] == ["debug", "release"],
        "unsupported architecture inventory",
    )
    require(set(policy["allowedPackages"]) == set(policy["packages"]), "package policy inventory differs")
    save(output / "rules.json", policy)
    tool, driver = compiler_driver(policy["tool"], output)
    capture(root, output, "candidate", policy, tool, driver)
    if args.controls:
        for role in ("forbidden", "cycle"):
            capture(control_checkout(root, output, role), output, role, policy, tool, driver)
    print(
        "PASS native architecture" + (" with two compiled controls" if args.controls else ""), flush=True
    )


if __name__ == "__main__":
    try:
        main()
    except (AuditError, OSError, ValueError, KeyError) as error:
        print("FAIL native architecture:", error, file=sys.stderr)
        raise SystemExit(1)
