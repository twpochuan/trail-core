"""Real Cargo manifests, compiler diagnostics and CLI subprocesses on fresh data."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def rejected(action, error, *messages):
    try:
        action()
    except error as exc:
        detail = str(exc)
        if not all(token in detail for token in messages):
            raise RuntimeError(f"Control failed for another reason: {detail}") from exc
    else:
        raise RuntimeError(f"Expected rejection containing {messages}")


def legal_text(binary, db):
    def call(**request):
        result = subprocess.run([binary, db], input=json.dumps(request).encode(),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        reply = json.loads(result.stdout)
        if reply["code"] != "ok":
            raise RuntimeError(f"public operation failed: {reply}")
        return reply

    call(op="init", history="demo")
    event = dict(format="trail-core/text-event/0", history="demo", object="note",
                 actor="ada", nonce="one", kind="create", parents=[], text="low priority")
    revision = call(op="put", event=event)["revision"]
    text = call(op="read_at", history="demo", object="note", revision=revision)["text"]
    if text != event["text"]:
        raise RuntimeError(f"policy words changed on write: {text}")


def run_controls(root, flags, target, binary, sha_version, checks):
    with tempfile.TemporaryDirectory(prefix="trail-architecture-") as tmp:
        copy = Path(tmp).resolve()
        for name in ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml"):
            shutil.copyfile(root / name, copy / name)
        for name in ("crates", "src"):
            shutil.copytree(root / name, copy / name)

        manifest = copy / "crates/trail-model/Cargo.toml"
        original = manifest.read_text(encoding="utf-8")
        for table, decl, expected in [
            ("target.'cfg(target_os = \"none\")'.build-dependencies",
             'reverse = { package = "trail-store", path = "../trail-store", optional = true }',
             ("trail-model -> trail-store", "alias=reverse", "kind=build", "optional=True")),
            ("dev-dependencies", 'test_helper = { package = "serde", version = "1" }',
             ("trail-model -> serde", "alias=test_helper", "kind=dev")),
        ]:
            manifest.write_text(f"{original}\n[{table}]\n{decl}\n", encoding="utf-8")
            rejected(lambda: checks.inventory(copy, flags), checks.GateError, *expected)
        manifest.write_text(original, encoding="utf-8")

        build = copy / "crates/trail-model/build.rs"
        build.write_text("fn main() {}\n", encoding="utf-8")
        rejected(lambda: checks.inventory(copy, flags), checks.GateError, "trail-model target inventory", "custom-build")
        build.unlink()
        checks.inventory(copy, flags)

        source = copy / "crates/trail-model/src/lib.rs"
        base = source.read_text(encoding="utf-8")
        env = dict(os.environ, CARGO_TARGET_DIR=str(target / "architecture-controls"))
        for code, diagnostics in [
            ('pub fn probe() { let _ = std::fs::read("probe.txt"); }',
             ("extern location for std does not exist", "std::fs::read")),
            ('extern crate std as host; pub fn probe() { let _ = host::fs::read("probe.txt"); }',
             ("extern location for std does not exist", "extern crate std as host")),
            ('pub unsafe fn probe() {}', ("declaration of an `unsafe` function",)),
        ]:
            source.write_text(f"{base}\n{code}\n", encoding="utf-8")
            rejected(lambda: checks.compile_target(copy, "trail-model", flags, env), checks.GateError, *diagnostics)

        legal_text(binary, copy / "fresh.db")
        registry_patch(copy, flags, sha_version, checks.resolved_sources, checks.GateError)
    print("OK architecture controls: renamed optional target build reverse edge, dev edge, build script, "
          "direct/aliased file access, unsafe, and accepted low priority text")


def registry_patch(copy, flags, version, resolved_sources, gate_error):
    with (copy / "Cargo.toml").open("a", encoding="utf-8") as f:
        f.write('\n[patch.crates-io]\nsha2 = { path = "replacement" }\n')
    package = copy / "replacement"
    (package / "src").mkdir(parents=True)
    (package / "src/lib.rs").write_text("", encoding="utf-8")
    (package / "Cargo.toml").write_text(f'[package]\nname="sha2"\nversion="{version}"\nedition="2024"\n',
                                        encoding="utf-8")
    # Cargo updates this copy's lock to the replacement; provenance must
    # still fail for the resolved package, beyond merely detecting a stale lock.
    rejected(lambda: resolved_sources(copy, [f for f in flags if f != "--locked"]), gate_error,
             "unexpected resolved source: trail-model -> sha2")
    print("OK architecture control: rejected local replacement of declared registry dependency sha2")
