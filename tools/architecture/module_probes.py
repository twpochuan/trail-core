"""Type-check isolated production modules with only their permitted dependencies in scope."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
POLICY = Path(__file__).resolve().parent / "keelume/native.json"


def cargo(directory, args, offline, expected_failure=None):
    cmd = ["cargo", *args, "--locked"]
    if offline:
        cmd.append("--offline")
    result = subprocess.run(cmd, cwd=directory, text=True, encoding="utf-8", errors="replace",
                            capture_output=True)
    if expected_failure is None:
        if result.returncode:
            raise RuntimeError(result.stderr + result.stdout)
    else:
        messages = [json.loads(line) for line in result.stdout.splitlines()]
        errors = [item for item in messages if item["reason"] == "compiler-message"
                  and item["message"]["level"] == "error"]
        if not (result.returncode and len(errors) == 1 and errors[0]["target"]["name"] == expected_failure
                and (errors[0]["message"]["code"] or {}).get("code") == "E0433"
                and "trail_store" in errors[0]["message"]["message"]):
            raise RuntimeError("expected only an unresolved trail_store in the input slice\n"
                               + result.stderr + result.stdout)
    return result.stdout


def closure(layers, name, ancestors=()):
    if name in ancestors or name not in layers:
        raise ValueError(f"invalid module dependency: {ancestors} -> {name}")
    result = {name}
    for dependency in layers[name]:
        result.update(closure(layers, dependency, ancestors + (name,)))
    return result


def add_probe(work, policy, package, rule, module, metadata):
    # Preserve the same module tree/bytes while omitting every higher or sibling layer.
    name = f"probe-{package}-{module}"
    dest = work / "probes" / name
    src = dest / "src"
    src.mkdir(parents=True)
    selected = sorted(closure(rule["layers"], module))
    original = work / rule["directory"] / "src"
    for item in selected:
        shutil.copyfile(original / f"{item}.rs", src / f"{item}.rs")
    prelude = "#![no_std]\nextern crate alloc;\n" if package == "trail-model" else ""
    (src / "lib.rs").write_text("#![allow(dead_code, unused_imports)]\n"
                                 + prelude + "".join(f"mod {item};\n" for item in selected), encoding="utf-8")

    # For these shallow public APIs a whole external crate is either available or absent.
    # More granular external restrictions continue to require compiler ownership facts.
    allowed = set(policy["allowedPackages"][package])
    owner = rule["crate"] + "::" + module
    external = policy["externalOwners"].get(owner)
    if external is not None:
        allowed &= {pkg for pkg, item in policy["packages"].items() if item["crate"] in external}
        # A permitted crate root can export types owned by private submodules.
        # The slice enforces crate visibility; rustc's native audit checks the
        # resolved owner of each reference, including those re-exports.
        if any(item.split("::", 1)[0] not in external for item in external):
            raise ValueError(f"submodule-only access requires an explicit portable probe: {owner}")
    deps, lines = [], []
    for dep in metadata["dependencies"]:
        key = dep["name"]
        if dep["kind"] or dep["target"] or dep["rename"] or dep["optional"]:
            raise ValueError(f"unhandled dependency scope: {package}/{key}")
        if key in policy["packages"] and key not in allowed:
            continue
        deps.append(key)
        options = ["default-features = " + json.dumps(dep["uses_default_features"]),
                   "features = " + json.dumps(dep["features"])]
        if dep.get("path"):
            destination = work / policy["packages"][key]["directory"]
            options.append("path = " + json.dumps(Path(os.path.relpath(destination, dest)).as_posix()))
        else:
            options.append("version = " + json.dumps(dep["req"]))
        lines.append(f"{json.dumps(key)} = {{ " + ", ".join(options) + " }")
    (dest / "Cargo.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.0.0"\nedition = "{metadata["edition"]}"\n'
        + "\n[dependencies]\n" + "\n".join(lines) + "\n", encoding="utf-8")
    # Additional local packages never need a floating resolution or new registry versions.
    with (work / "Cargo.lock").open("a", encoding="utf-8") as lock:
        lock.write(f'\n[[package]]\nname = "{name}"\nversion = "0.0.0"\n')
        if deps:
            lock.write("dependencies = " + json.dumps(sorted(deps)) + "\n")
    return name


def check(offline):
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    metadata = json.loads(cargo(ROOT, ["metadata", "--format-version=1", "--no-deps"], offline))
    packages = {item["name"]: item for item in metadata["packages"]}
    if set(packages) != set(policy["packages"]):
        raise ValueError("workspace package inventory differs from native policy")
    with tempfile.TemporaryDirectory(prefix="trail-module-") as temp:
        work = Path(temp)
        for name in ("Cargo.lock", "rust-toolchain.toml"):
            shutil.copyfile(ROOT / name, work / name)
        for name in ("src", "crates"):
            shutil.copytree(ROOT / name, work / name)
        original = (ROOT / "Cargo.toml").read_text(encoding="utf-8")
        # The scratch workspace has the original product and extra slice packages.
        members = [item["directory"] for item in policy["packages"].values() if item["directory"] != "."]
        manifest, count = re.subn(r"(?m)^members\s*=\s*\[[^\]]*\]", "members = " +
                                  json.dumps([*members, "probes/*"]), original)
        if count != 1:
            raise ValueError("expected one workspace member inventory")
        (work / "Cargo.toml").write_text(manifest, encoding="utf-8")
        targets = []
        for pkg, rule in policy["packages"].items():
            modules = set(rule["layers"]) - {""}
            actual = {p.relative_to(work / rule["directory"]).as_posix()
                      for p in (work / rule["directory"] / "src").rglob("*.rs")}
            if actual != {rule["entry"], *(f"src/{name}.rs" for name in modules)}:
                raise ValueError(f"unexpected module source layout: {pkg}")
            for module in sorted(modules):
                targets.extend(["-p", add_probe(work, policy, pkg, rule, module, packages[pkg])])
        for profile in ("dev", "release"):
            cargo(work, ["check", *targets, "--profile", profile], offline)
            print(f"{profile}: {len(targets) // 2} isolated module slices passed", flush=True)

        # The identical new reference builds in the real temporary CLI, but only
        # the isolated parser must fail; a missing dependency/toolchain is not a pass.
        parser_probe = "probe-trail-core-input"
        for source in (work / "src/input.rs", work / "probes" / parser_probe / "src/input.rs"):
            with source.open("a", encoding="utf-8") as f:
                f.write("\n#[allow(dead_code)] fn forbidden_store_access() { let _entry = trail_store::Store::open; }\n")
        for profile in ("dev", "release"):
            cargo(work, ["check", "-p", "trail-core", "--bin", "trail", "--profile", profile], offline)
            cargo(work, ["check", "-p", parser_probe, "--profile", profile, "--message-format=json"],
                  offline, expected_failure=parser_probe.replace("-", "_"))
            print(f"{profile}: complete CLI compiles, input slice rejects trail_store (E0433)", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="use the local Cargo package cache")
    try:
        check(parser.parse_args().offline)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        parser.exit(1, f"FAIL module probes: {exc}\n")
