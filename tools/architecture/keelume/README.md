# Checking Rust dependency direction

From the repository root, the policy engine can be checked independently:

```sh
node --test tools/architecture/keelume/engine/policy.test.mjs
```

Once the production Rust workspace exists, map `native.json` and the module inventory to its source files. The compiler audit builds the bundled driver and collects references to resolved Rust definitions in three separate build directories. Give it a fresh, writable output directory outside the repository:

```sh
audit_parent="$(mktemp -d)"
python3 -B tools/architecture/keelume/upstream_gate.py --project . --output "$audit_parent/receipts" --controls
```

The original local audit covered macOS arm64 with Rust 1.97.1, the matching `rustc-dev`, Node.js 22 or later, and Python 3.9 or later. It built offline with the dependencies in the workspace's `Cargo.lock` already cached. The driver script checks the compiler version, commit, and target and reports a missing toolchain as an error. The evidence covers ordinary dev and release builds on that target. Test targets, third-party crate internals, and calls resolved at runtime require separate evidence.

The policy inventory records workspace packages, production targets, lexical modules, both build profiles, and permitted reference directions. In the original workspace, the CLI could call the store entry point, while its input parser had no dependency on the store. The store's `refs` module could call `events`, and both could call `error`. The model had no dependency on another workspace package. The audit verifies each file using the hash of the input seen by the compiler. Raw facts record the run ID, target, compiler completion marker, and owners of both ends of each resolved reference. Each target and profile requires exactly one fresh record. Review the inventory when adding a package, target, module, feature, or build configuration. [Policy inventory](native.json)

Two controls add references in separate copies of the workspace. Both copies still compile. In the first, the input parser references the store entry point directly. The audit must report exactly one forbidden edge in an acyclic graph. In the second, `events` references a handler in `refs`, creating a cycle with the existing reference from `refs` to `events`. The audit must report one forbidden edge, two edges belonging to the cycle, and the named two-module strongly connected component. A missing, extra, or different violation in either profile fails the audit.

The output directories `candidate`, `forbidden`, and `cycle` each contain `debug/architecture.json`, `release/architecture.json`, and raw records under `facts/`. The output file `tool.json` records the actual compiler version and driver digest. To audit a candidate with a trusted revision of the checker, run that revision's `upstream_gate.py` with `--project` pointing at the candidate. Use `--policy-root` to select a trusted directory containing `native.json`.

## Provenance

The shared engine was copied from `tools/architecture/keelume/engine` in QuestionTrail CLI at commit `a06f241cb897bf5f8beec1e754f9910ba6133184`. The five program files and the upstream provenance records were copied byte for byte. The upstream manifest identifies the original Keelume revision and the SHA-256 digests of the driver and policy engine. The local manifest lists the digests of all imported engine files. This repository maintains its own workspace and source inventories, local build procedure, acceptance criteria, and two controls. The audit can run from an independent checkout. [Upstream manifest](engine/provenance.json) | [Local engine manifest](engine-digests.json)
