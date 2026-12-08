"""Verify the candidate's three Cargo targets and compile their declared boundaries."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CRATES_IO = "registry+https://github.com/rust-lang/crates.io-index"

# Expected production targets and their complete *direct* declaration sets.
# The feature flag on each dependency records whether its defaults are enabled.
TARGETS = {
    "trail-core": ("Cargo.toml", "bin", "trail", "src/main.rs"),
    "trail-store": ("crates/trail-store/Cargo.toml", "lib", "trail_store", "crates/trail-store/src/lib.rs"),
    "trail-model": ("crates/trail-model/Cargo.toml", "lib", "trail_model", "crates/trail-model/src/lib.rs"),
}
EDGES = {
    "trail-core": {"trail-store": (True, ()), "serde": (True, ("derive",)), "serde_json": (True, ())},
    "trail-store": {"trail-model": (True, ()), "rusqlite": (True, ("bundled",)), "serde_json": (True, ())},
    "trail-model": {"sha2": (False, ()), "serde": (False, ("alloc", "derive")), "serde_json": (False, ("alloc",))},
}


class GateError(Exception):
    pass


def cargo(root, *args, env=None):
    result = subprocess.run(["cargo", *args], cwd=root, env=env, text=True, encoding="utf-8",
                            errors="replace", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise GateError(result.stderr + result.stdout)
    return result.stdout


def inventory(root, flags):
    meta = json.loads(cargo(root, "metadata", "--format-version=1", "--no-deps", *flags))
    packages = {item["name"]: item for item in meta["packages"]}
    if (Path(meta["workspace_root"]).resolve() != root or set(packages) != set(TARGETS)
            or len(meta["workspace_members"]) != len(TARGETS)):
        raise GateError(f"workspace package inventory: {sorted(packages)}")
    for name, (manifest, kind, target, source) in TARGETS.items():
        item = packages[name]
        actual = [(t["kind"], t["crate_types"], t["name"], Path(t["src_path"]).resolve(),
                   t.get("required-features", [])) for t in item["targets"]]
        if Path(item["manifest_path"]).resolve() != root / manifest or actual != [
                ([kind], [kind], target, root / source, [])]:
            raise GateError(f"{name} target inventory: {actual}")
        seen = set()
        for dep in item["dependencies"]:
            peer = dep["name"]  # Cargo's canonical name even when specified via package=...
            detail = (f"{name} -> {peer} (alias={dep['rename']}, kind={dep['kind']}, "
                      f"target={dep['target']}, optional={dep['optional']})")
            config = (dep["uses_default_features"], tuple(sorted(dep["features"])))
            if (EDGES[name].get(peer) != config or dep["rename"] or dep["kind"] or dep["target"]
                    or dep["optional"] or peer in seen):
                raise GateError(f"unexpected dependency: {detail}")
            if peer in TARGETS:
                expected_dir = (root / TARGETS[peer][0]).parent
                if dep.get("source") or Path(dep.get("path", ".")).resolve() != expected_dir:
                    raise GateError(f"unexpected workspace source: {detail}")
            elif dep.get("source") != CRATES_IO or dep.get("path"):
                raise GateError(f"unexpected registry source: {detail}")
            seen.add(peer)
        if seen != set(EDGES[name]) or item["features"]:
            raise GateError(f"{name} dependencies/features differ: {seen}, {item['features']}")
    return Path(meta["target_directory"])


def resolved_sources(root, flags):
    # A [patch] can preserve the declaration while replacing what Cargo builds.
    # Check the resolved source of each direct edge on this host, too.
    rustc = subprocess.check_output(["rustc", "-vV"], text=True)
    host, = [line.split(": ", 1)[1] for line in rustc.splitlines() if line.startswith("host: ")]
    meta = json.loads(cargo(root, "metadata", "--format-version=1", "--all-features",
                            "--filter-platform", host, *flags))
    packages = {pkg["id"]: pkg for pkg in meta["packages"]}
    nodes = {node["id"]: node for node in meta["resolve"]["nodes"]}
    for package_id in meta["workspace_members"]:
        name = packages[package_id]["name"]
        for edge in nodes[package_id]["deps"]:
            peer = packages[edge["pkg"]]
            if peer["name"] in TARGETS:
                expected = root / TARGETS[peer["name"]][0]
                valid = Path(peer["manifest_path"]).resolve() == expected and peer["source"] is None
            else:
                valid = peer["source"] == CRATES_IO
            if peer["name"] not in EDGES[name] or not valid:
                raise GateError(f"unexpected resolved source: {name} -> {peer['name']} ({peer['manifest_path']})")
    return {pkg["name"]: pkg["version"] for pkg in packages.values() if pkg["source"] == CRATES_IO}


def compile_target(root, name, flags, env=None):
    _, kind, target, _ = TARGETS[name]
    compiler = ["-Funsafe_code"]
    if name == "trail-model":
        # rustc lazily loads this binding if and only if the crate references
        # std. This also covers explicit imports, aliases and the std prelude.
        absent = root / "tools" / "architecture" / "deliberately-absent-libstd.rlib"
        if absent.exists():
            raise GateError(f"model std override must be absent: {absent}")
        compiler += ["--extern", f"std={absent}"]
    selection = ["--bin", target] if kind == "bin" else ["--lib"]
    output = cargo(root, "rustc", "-p", name, *selection, "--all-features", *flags,
                   "--message-format=json-render-diagnostics", "--", *compiler, env=env)
    if kind == "bin":
        for row in map(json.loads, output.splitlines()):
            if row.get("reason") == "compiler-artifact" and row["target"]["name"] == target and row["executable"]:
                return Path(row["executable"])
        raise GateError(f"no executable from cargo rustc for {target}")
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--controls", action="store_true", help="run known-bad boundaries and a valid policy-text write")
    opts = parser.parse_args()
    flags = ["--locked"] + (["--offline"] if opts.offline else [])
    cache = inventory(ROOT, flags)
    versions = resolved_sources(ROOT, flags)
    compile_target(ROOT, "trail-model", flags)
    compile_target(ROOT, "trail-store", flags)
    binary = compile_target(ROOT, "trail-core", flags)
    print("OK architecture: 3 Cargo packages/targets, all direct declarations, model without std, local unsafe forbidden")
    if opts.controls:
        from controls import run_controls
        run_controls(ROOT, flags, cache, binary, versions["sha2"], sys.modules[__name__])


if __name__ == "__main__":
    try:
        main()
    except GateError as exc:
        sys.exit(str(exc))
