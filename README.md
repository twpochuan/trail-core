# trail-core

trail-core helps people and AI agents trace a decision back to its evidence. When a source changes, they can start from that source and find decisions worth revisiting.

## Why trail-core exists

Your team puts a proposed restore procedure on hold because a reviewer spots a gap in the guide. It leaves out the step for recovering a key offline. Six months later, someone adds the missing instructions.

Git shows you exactly what changed in the guide. The reason that edit matters might be buried in a closed pull request, a teammate's notes or an old agent session. **How would the next maintainer know to look for a proposal they never saw?**

## How the next maintainer finds it

The author uses `trail brief` to record the proposal and cite the original passage in `docs/restore.md`. The reviewer attaches the objection to that exact version of the proposal.

With those records and the Git history, the next maintainer can run `trail brief check --path docs/restore.md`. The report identifies the proposal, shows the objection and flags the changed file. The maintainer can reopen the original passage and judge whether the new instructions address the concern.

If someone revises the proposal, each review stays with the version the reviewer actually read. That keeps an old objection in context and prevents an earlier endorsement from carrying over to an unreviewed change.

[Walk through the restore example](docs/m1-contract.md#five-step-paper-walkthrough) or [replay a handoff using this repository's Git history](docs/git-handoff.md#replay).

## Build a tool with trail-core

Embed the Rust libraries or use the `trail` CLI and its JSON protocol. Each source, decision and review has a stable identity and immutable revisions. Tools can exchange [Draft 2 events](docs/git-handoff.md#wire-decision) in atomic packets and reconstruct the same links in a separate SQLite store. Each application decides which revisions to adopt and can publish its choice through a local named reference using compare-and-swap.

## Store and retrieve an event

Build with `cargo build --locked`. From the repository root, the following commands initialize a store, write the example source and read it back by exact coordinate. Ingest also accepts `-` for standard input. The returned coordinate contains the revision ID computed over the canonical event body.

```sh
target/debug/trail --store ./demo-store init
target/debug/trail --store ./demo-store event ingest fixtures/event-2-draft/valid/S1.json
target/debug/trail --store ./demo-store event get 11111111-1111-4111-8111-111111111111 01ARZ3NDEKTSV4RRFFQ69G5FAV --rev sha256:ed4c2e2fb7119c137e9405a5931e99be5be60ffdfeaaf2b44d2e7e684054e58a
```

The ingest command takes one complete event body. A revision uses the same permanent key and lists its parents. An exact read returns the canonical JSON body. The local decoder accepts up to 64 nested containers and reports `resource_limit` on deeper input.

## Exchange history and claim work

Use `trail event export` to write a packet and `trail event import FILE` to admit it into another initialized store. The import accepts records in any order and publishes the whole packet in one transaction. Reimporting the same records inserts zero events. Local ref generations and accepted request receipts stay with the issuing store.

```sh
trail --store ./first init
trail --store ./first event ingest fixtures/event-2-draft/valid/S1.json
trail --store ./first event ingest fixtures/event-2-draft/valid/D1.json
trail --store ./first event export > history.json
trail --store ./second init
trail --store ./second event import history.json
trail --store ./second ref cas fixtures/event-2-draft/cas/claim.json
trail --store ./second ref get refs/work/restore
```

Read current heads using `event get ORIGIN ULID`. Add `--rev ID` for an immutable read. Use `event incoming ORIGIN ULID --rev ID` for incoming edges and `alias lookup FILE` for an exact string-annotation match on any head. Ref CAS and alias lookup accept the JSON requests in the [wire contract](docs/m1-contract.md). A stored request receipt can be replayed after clearing or reclaiming the ref.

**Before sharing a packet**, check that the recipient may see the entire event history, including earlier drafts. Import can change the current heads of an existing object. The receiving application decides which revisions to adopt and how to authenticate the recorded authors.

### Keep local history safe

`trail init` creates `.trail/store/.gitignore` with a single `*` rule for the default store under the current directory. This includes `--store .trail/store`, `--store ./.trail/store` and the corresponding absolute path. Existing ignore files are preserved. If you have your own rules or use a custom directory, verify that they cover the database and its journal files. Commit only `.trail/repo-id` to share the repository identity.

**Upgrading an existing store?** Run `trail init` once from the same directory to add a missing ignore file. Ordinary reads and writes do not install it. Check `git status --short -- .trail/store` and `git ls-files -- .trail/store` before committing. An ignore rule cannot untrack a database or remove it from Git history.

**Git cleanup can delete local history.** Preview ignored files with `git clean -ndX`. A cleanup that removes ignored files can delete the entire store, including local refs and receipts. For long-lived data, use `--store` with a directory outside the checkout and keep a complete backup. An event export alone omits local authority state.

New local stores use SQLite WAL. Use `init --journal delete` to select rollback journaling. In WAL mode an open snapshot can postpone checkpoint progress and allow the WAL file to grow. The store API can back up a consistent snapshot to a fresh destination and rebuild its derived indexes from immutable history. A backup includes the local authority, ref generations and receipts.

Both `init` and ordinary reads check the database version and authority before changing the journal. Unversioned stores from the first implementation migrate on open. For `unsupported_store_schema`, use a compatible version of trail. If a current store is missing its authority, events, refs or receipts, restore a complete backup. Rebuilding the indexes cannot recover those records.

## Hand off a decision about a Git file

Choose Git with `git --no-lazy-fetch --version`. Set `TRAIL_GIT` or pass `--git EXE` when that executable is outside the default command path. In the Git checkout, run `trail repo init UUID` with a lowercase UUID, then commit the resulting `.trail/repo-id` to share its identity with clones. For existing history without a tracked declaration, its custodian can supply the same explicit `--repo-id UUID` to each client. Select the Git checkout with `--repo DIR`, the immutable comparison with `--at REV`, and the identity-declaring commit with `--binding REV`. Both selectors default to HEAD.

Each producing command accepts a JSON file or standard input and prints a full coordinate. Supply a nonempty `actor`, a `text` string, and optionally `actor_type` (defaults to `human`) or a readable `alias`. To revise one object, pass its exact `parent` coordinate and the full replacement request.

| Command | Additional request fields |
|---|---|
| `trail brief source FILE` | Repository-relative `path` and optional one-based inclusive `lines`, such as `[10,25]`. |
| `trail brief decide FILE` | `cites`, an array of exact revision coordinates. |
| `trail brief review FILE` | `stance` (`verifies` or `contradicts`) and `to`, the exact decision coordinate. |

Share the coordinate printed by `brief decide`. A receiver can import the event packet, select the same repository binding and run these commands from its own store.

```sh
trail brief check --coordinate decision.json
trail brief check --path docs/spec.md
trail brief open anchor.json
```

The coordinate report lists the object's current heads, exact review targets and authors, directly cited evidence, and unresolved direct citations. A path report finds the heads that still rely on a matching pin. Use exact repository-relative names. Absolute paths, empty components, `.` and `..` return `invalid_path`. Each evidence row includes `target` and `at`. Pass those two fields together as `anchor.json` to read the original bytes. A file change concerns the entire blob, including changes outside the cited lines.

**To reproduce a report**, preserve the event packet used for the reading and the required Git objects and commit IDs. `--at` selects the Git comparison. Later imports can change the reviews visible at that same commit. See [how to capture and replay a handoff](docs/independent-reader.md).

A report reads each matching path once at the selected commit and compares the resulting tree entry with every historical pin. Rust callers receive `BriefFacts` from `Store::brief_for_path` and `Store::brief_for_object`. The snapshot holds heads, citations, unresolved coordinates, current reviews and anchors grouped by revision. Use `Store::get` for complete event bytes.

For Rust clients, use `trail_model::parse_json`, `Coordinate::try_from` and `GitAnchor::try_from` directly for request validation. `Store::ingest_value` accepts locally constructed events. Use `Store::ingest` or `Store::import_packet` for external bytes so the decoder can check duplicate keys and the original number tokens.

## Native candidates

The manual workflow packages four native targets from one verified commit on `main`. macOS support is Apple Silicon only. Linux supports x86-64 and ARM64 with GNU libc, and Windows supports x64 MSVC. Each archive ships the executable and the Apache 2.0 license. Candidate runs provide downloadable archives, per-target build manifests, SHA-256 checksums and a version preview. [Native builds and release procedure](docs/native-candidate.md#hosted-candidates-and-releases)

## Contributor checks

Install the CrateLens v0.1.1 archive for your host. Keep `cratelens` and `cratelens-driver` together in a directory on your command path. In the repository root, install the matching Rust components with `rustup component add rustc-dev llvm-tools-preview` and run `cratelens doctor` to check your setup. CI uses the same configuration and strict waiver checks. [CrateLens v0.1.1 installation and release assets](https://github.com/twpochuan/cratelens/releases/tag/v0.1.1)

```sh
cratelens check --config cratelens.toml --strict-waivers
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
```

Foundation runs on PRs and pushes to `main`. Run `python3 -B tests/release_cases.py` with Python 3.11 or later to check version selection and publication offline. Foundation also builds the CLI and exercises event exchange, ref races, Git comparisons and the recorded handoff on each supported platform. The handoff replay requires full Git history and a Git executable that supports `--no-lazy-fetch`. For the optional offline Lean model, run `python3 tools/check.py --lean` after installing the pinned Lean toolchain, or select an executable with `--lean PATH`. [Foundation workflow](.github/workflows/foundation.yml)

## Project documents

[Engineering roadmap](ROADMAP.md) | [M1 protocol contract (Draft 2)](docs/m1-contract.md) | [M2 implementation plan](docs/m2-implementation-plan.md) | [M2.5 hardening plan](docs/m2-5-hardening-plan.md) | [Cross-application design](docs/cross-application.md) | [Lean model](proofs/TreeAdmission.lean) | [Architecture rules](cratelens.toml)
