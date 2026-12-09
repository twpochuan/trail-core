"""Check the resolved public signatures of trail-store using the pinned rustdoc JSON."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SQLITE_CRATES = {"rusqlite", "libsqlite3_sys"}
# In rustdoc format 57 these collections contain child item IDs. Tuple types
# also use "tuple", but their elements are type objects instead of item IDs.
CHILDREN = {"items", "fields", "tuple", "variants", "impls", "implementations"}


def references(value):
    """Yield resolved path/re-export IDs and contained declaration IDs, never literals."""
    if isinstance(value, list):
        for child in value:
            yield from references(child)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key == "id" and child is not None:
                yield child
            elif key in CHILDREN and isinstance(child, list):
                for item in child:
                    if isinstance(item, int):
                        yield item
                    else:
                        yield from references(item)
            else:
                yield from references(child)


def leaks(doc):
    if doc["format_version"] != 57 or doc["includes_private"]:
        raise ValueError("expected public-only rustdoc JSON format 57 from the tracked compiler")
    index, paths = doc["index"], doc["paths"]
    root = index[str(doc["root"])]
    if root["name"] != "trail_store" or not root["inner"]["module"]["is_crate"]:
        raise ValueError("wrong rustdoc crate root")
    sqlite = {int(i) for i, item in doc["external_crates"].items() if item["name"] in SQLITE_CRATES}
    pending = deque([(root, root["name"])])
    visited, found = set(), set()
    while pending:
        item, site = pending.popleft()
        if item["id"] in visited:
            continue
        visited.add(item["id"])
        kind, body = next(iter(item["inner"].items()))
        if kind == "extern_crate":
            # This form has no target ID. The pinned schema carries the original
            # crate name in rename when the public binding uses an alias.
            crate = body["rename"] or body["name"]
            if crate in SQLITE_CRATES:
                found.add((site, crate))
        for target in references(body):
            key = str(target)
            summary = paths.get(key)
            if summary and summary["crate_id"] in sqlite:
                found.add((site, "::".join(summary["path"])))
                continue
            child = index.get(key)
            if child and child["crate_id"] == root["crate_id"] and target not in visited:
                child_kind, child_body = next(iter(child["inner"].items()))
                if child_kind == "impl" and (child_body["is_synthetic"]
                        or (child["span"] is None and child_body["blanket_impl"] is not None)):
                    continue
                name = child["name"]
                if child_kind == "use":
                    name = child_body["name"]
                pending.append((child, site + "::" + (name or child_kind)))
    return found


def inspect(root, target_dir, offline):
    command = ["cargo", "rustdoc", "-p", "trail-store", "--lib", "--locked", "--target-dir", target_dir]
    if offline:
        command.append("--offline")
    # Include #[doc(hidden)] public APIs. Ordinary private fields stay stripped.
    command.extend(["--", "-Z", "unstable-options", "--document-hidden-items", "--output-format", "json"])
    subprocess.run(command, cwd=root, check=True,
                   env={**os.environ, "RUSTC_BOOTSTRAP": "trail_store"})
    return leaks(json.loads((target_dir / "doc/trail_store.json").read_bytes()))


def control(copy, target_dir, offline):
    copy.mkdir()
    for name in ["Cargo.toml", "Cargo.lock", "rust-toolchain.toml"]:
        shutil.copyfile(ROOT / name, copy / name)
    for name in ["src", "crates"]:
        shutil.copytree(ROOT / name, copy / name)
    with (copy / "crates/trail-store/src/lib.rs").open("a", encoding="utf-8") as out:
        out.write("""
pub mod api_control {
    type PrivateAlias = rusqlite::Connection;
    #[doc(hidden)] pub type LeakedAlias = PrivateAlias;
    pub use rusqlite::Error as Reexport;
    pub struct Fields { pub row: rusqlite::Row<'static> }
    pub enum Payload { Sql(rusqlite::types::Value) }
    pub fn via_signature() -> Option<rusqlite::Statement<'static>> { None }
    pub trait Handle { type Output; }
    impl Handle for Fields { type Output = rusqlite::Transaction<'static>; }
}
""")
    exposed = inspect(copy, target_dir, offline)
    # Check names at the declaration and definition ends. A failed rustdoc run
    # or an unrelated diagnostic cannot satisfy any control.
    endpoints = {(site.rsplit("::", 1)[-1], target.rsplit("::", 1)[-1]) for site, target in exposed}
    expected = {("LeakedAlias", "Connection"), ("Reexport", "Error"), ("row", "Row"),
                ("0", "Value"), ("via_signature", "Statement"), ("Output", "Transaction")}
    if endpoints != expected:
        raise ValueError(f"incorrect control results: {sorted(exposed)}")
    for site, target in sorted(exposed):
        print(f"OK rejected public API control: {site} exposes {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="trail-public-api-") as tmp:
        work = Path(tmp)
        found = inspect(ROOT, work / "target", args.offline)
        if found:
            for site, target in sorted(found):
                print(f"FAIL public store API: {site} exposes {target}")
            return 1
        print("OK public store API: no SQLite types reachable from the crate root", flush=True)
        if args.controls:
            control(work / "control", work / "target", args.offline)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"FAIL public store API: {exc}")
