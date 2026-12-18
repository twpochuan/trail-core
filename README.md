<div align="center">

# trail-core

**Infrastructure for records that agents can build on.**

[![Event format Draft 2](https://img.shields.io/badge/event%20format-Draft%202-5366A3)](docs/m1-contract.md)
[![Rust toolchain 1.100.1](https://img.shields.io/badge/rust-1.100.1-E43717?logo=rust&logoColor=white)](rust-toolchain.toml)
[![License Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[Why trail-core](#why-trail-core-exists) · [How it works](#how-it-works) · [Recorded handoff](#a-handoff-you-can-replay) · [Quick start](#quick-start) · [Roadmap](ROADMAP.md)

</div>

---

## Why trail-core exists

**What would we keep if keeping a record were almost effortless?**

A week of investigation can leave behind a paragraph of conclusions. It takes time to document the alternatives we ruled out, the evidence that changed our minds and the questions we left open. Often we only discover which details mattered months later.

AI agents change the cost of keeping those details. An agent can record observations as it works, link a finding to the evidence it used and document a correction when new evidence arrives.

> What did we rule out last time, and does the reason still hold?

We want to be able to ask that question six months later, in a new conversation with a different agent. Given access to the records and their sources, the agent should be able to check the original evidence and explain what changed.

## How it works

We're building trail-core as local-first infrastructure for our own applications. In those applications, people ask questions and agents do most of the recording, retrieval and correction. Each application decides what to capture, which sources to trust and how to explain the results.

Each record has a stable identity and a history of immutable revisions. **Correcting a source leaves earlier citations intact.** A report that cited the original version still points to it. If two agents independently revise the same record, both versions remain available for inspection.

Applications can use the Rust libraries or the `trail` CLI and its JSON protocol. They can exchange [event packets](docs/git-handoff.md#wire-decision) and reconstruct the same links in a separate SQLite store.

We use [concrete workflows](docs/cross-application.md#when-to-use-each-case) to decide which capabilities belong in the core. An agent can [finish reading a fixed history](docs/event-pages.md) while another corrects the evidence, then catch up on what changed. [Local measurements](docs/catch-up-cost.md) show when a full replay can still be faster.

We don't yet know the full range of things that can be built on it. That's part of what we're trying to find out.

## A handoff you can replay

The first client, `trail brief`, connects decisions and reviews to evidence in Git. We used it to record a decision about trail-core itself. When the rules for annotation keys became more precise, could we keep the existing revision IDs?

One agent recorded the decision and cited the original contract. A second agent recomputed four published IDs and found that all four examples already met the tighter rules. Its review spelled out the limits of that finding.

> This supports retaining those IDs. Other historical inputs would need separate evidence.

Using a fresh store, a receiving agent imported the [three records](fixtures/git-handoff/events.json), found the review of that exact decision and reopened the original passage in Git. An [independent Python reader](docs/independent-reader.md) recovered the same decision, review and passage from the packet and Git history.

[Replay the recorded handoff](docs/git-handoff.md#replay) or [walk through a restore plan and its review](docs/m1-contract.md#five-step-paper-walkthrough).

## Quick start

In the restore example, a reviewer clarifies that the missing step concerns **offline** key recovery. Can we still read the original objection? From the repository root, load the source, decision and both versions of the review into a temporary store.

```sh
cargo build --locked
demo=$(mktemp -d)
target/debug/trail --store "$demo/first" init
for event in S1 D1 R1 R2; do
  target/debug/trail --store "$demo/first" event ingest "fixtures/event-2-draft/valid/$event.json"
done

origin=22222222-2222-4222-8222-222222222222
review=01ARZ3NDEKTSV4RRFFQ69G5FAV
target/debug/trail --store "$demo/first" event get "$origin" "$review"
target/debug/trail --store "$demo/first" event get "$origin" "$review" \
  --rev sha256:99e1e94959436253d9181a2d376d0ca855a921ef0d37923fa816ebc03a3d5f36
```

The first read lists only the current revision, [R2](fixtures/event-2-draft/valid/R2.json). The exact read returns the canonical JSON for [R1](fixtures/event-2-draft/valid/R1.json), including the original wording, “The procedure omits the key-recovery step.” Both revisions point to the same decision.

`event ingest` takes one complete event body from a file or `-` for standard input. It returns a coordinate with the revision ID computed over the canonical event body. A revision uses the same permanent key and lists its parents. The local decoder accepts up to 64 nested containers and reports `resource_limit` on deeper input.

## Exchange history and claim work

Continue in the same shell to import the history into a second store. The import accepts records in any order and publishes the whole packet in one transaction. Reimporting the same records inserts zero events.

Each application decides which revisions to adopt. Here the receiving application uses compare-and-swap to point a local named reference at the decision. Ref generations and accepted request receipts stay with the issuing store.

```sh
target/debug/trail --store "$demo/first" event export > "$demo/history.json"
target/debug/trail --store "$demo/second" init
target/debug/trail --store "$demo/second" event import "$demo/history.json"
target/debug/trail --store "$demo/second" ref cas fixtures/event-2-draft/cas/claim.json
target/debug/trail --store "$demo/second" ref get refs/work/restore
```

Read current heads using `event get ORIGIN ULID`. Add `--rev ID` for an immutable read. Use `event incoming ORIGIN ULID --rev ID` for incoming edges and `alias lookup FILE` for an exact string-annotation match on any head. Ref CAS and alias lookup accept the JSON requests in the [wire contract](docs/m1-contract.md). After a lost reply, use [`ref receipt FILE`](docs/recovery.md#inspect-a-lost-cas-reply) to inspect the accepted request and its original reply without attempting another write. A cleared or reclaimed ref can have a different value today.

**Before sharing a packet**, check that the recipient may see the entire event history, including earlier drafts. Import can change the current heads of an existing object. The receiving application decides which revisions to adopt and how to authenticate the recorded authors.

An agent can keep reading an earlier view after another writer corrects a source. Use [`event cut` and `event page`](docs/event-pages.md) to retain the event set and limit each response by item count and encoded bytes. The same cut supports exact lookups, historical heads and incoming links. To [catch up](docs/event-pages.md#catch-up-after-a-completed-read), request additions since the last completed cut and import the whole interval before advancing.

### Keep local history safe

**Before opening an unversioned WP-01 store, [stop old writers and preserve the original](docs/recovery.md#upgrade-an-unversioned-store).** `init`, `store check` and ordinary reads migrate it in place. Use `store restore` to upgrade only a copy. `ref receipt` requires the current schema and refuses WP-01.

`event export` reads the stored history without recomputing every revision ID. To verify the local history first, run `store check`. If writers may advance between commands, export from an isolated [verified snapshot](docs/recovery.md) to share exactly what was checked. Import validates the packet again at the receiver.

`trail init` creates `.trail/store/.gitignore` with a single `*` rule for the default store under the current directory. This includes `--store .trail/store`, `--store ./.trail/store` and the corresponding absolute path. Existing ignore files are preserved. If you have your own rules or use a custom directory, verify that they cover the database and its journal files. Commit only `.trail/repo-id` to share the repository identity.

For a default store already on the current schema, run `trail init` once from the same directory to add a missing ignore file. Ordinary reads and writes do not install it. Check `git status --short -- .trail/store` and `git ls-files -- .trail/store` before committing. An ignore rule cannot untrack a database or remove it from Git history.

**Git cleanup can delete local history.** Preview ignored files with `git clean -ndX`. A cleanup that removes ignored files can delete the entire store, including local refs and receipts. For long-lived data, use `--store` with a directory outside the checkout and keep a complete backup. An event export alone omits local authority state.

New local stores use SQLite WAL. Use `init --journal delete` to select rollback journaling. In WAL mode an open snapshot can postpone checkpoint progress and allow the WAL file to grow. The store API can back up a consistent snapshot to a fresh destination and rebuild its derived indexes from immutable history. A backup includes the local authority, ref generations, receipts and retained event cuts.

Both `init` and ordinary reads check the database version and authority before changing the journal. For `unsupported_store_schema`, use a compatible version of trail.

If a current store is missing its authority, events, refs or receipts, restore a complete backup. Rebuilding the indexes cannot recover those records.

Use `trail store check` to compare the current store with a replay of its events and accepted requests. Use `trail store backup DIR` to take a verified snapshot. To rehearse recovery, run `trail --store DIR store restore FRESH_DIR` and keep the copy isolated. Both copies share an authority ID. Reconcile later writes before resuming publication. See the [recovery procedure](docs/recovery.md) for error codes and when to run `trail store rebuild`.

## Hand off a decision about a Git file

Choose Git with `git --no-lazy-fetch --version`. Set `TRAIL_GIT` or pass `--git EXE` when that executable is outside the default command path. In the Git checkout, run `trail repo init UUID` with a lowercase UUID, then commit the resulting `.trail/repo-id` to share its identity with clones. For existing history without a tracked declaration, its custodian can supply the same explicit `--repo-id UUID` to each client. Select the Git checkout with `--repo DIR`, the immutable comparison with `--at REV`, and the identity-declaring commit with `--binding REV`. Both selectors default to HEAD.

Each producing command accepts a JSON file or standard input and prints a full coordinate. Supply a nonempty `actor`, a `text` string and optionally a readable `alias`. For an agent author, set `"actor_type": "agent"`. The default is `human`. To revise one object, pass its exact `parent` coordinate and the full replacement request.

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

Two agents can cite the same old departure notice for different reasons. One never received the correction. The other received it and questioned it. The [reconstruction example](docs/m3-history-reads.md#what-can-a-new-reader-recover) shows which records let a new reader tell them apart.

The [Git exchange walkthrough](docs/git-exchange.md) explores two independent proposals. Git merges their files cleanly. Trail still shows two heads, while the local ref keeps the original decision and its review remains discoverable.

## Native candidates

The manual workflow packages four native targets from one verified commit on `main`. macOS support is Apple Silicon only. Linux supports x86-64 and ARM64 with GNU libc, and Windows supports x64 MSVC. Each archive ships the executable and the Apache 2.0 license. Candidate runs provide downloadable archives, per-target build manifests, SHA-256 checksums and a version preview. [Native builds and release procedure](docs/native-candidate.md#hosted-candidates-and-releases)

## Contributor checks

Builds, tests and architecture checks use [Rust 1.100.1](rust-toolchain.toml). Run the commands below from the repository root so rustup selects the project toolchain. CrateLens needs a Git checkout to count lines in tracked files.

For architecture checks, install [CrateLens v0.2.0](https://github.com/twpochuan/cratelens/releases/tag/v0.2.0) for your host. Verify the archive against `SHA256SUMS` and put both `cratelens` and `cratelens-driver` from that archive together on `PATH`. Add the two extra components for the compiler driver.

```sh
rustup component add rustc-dev llvm-tools-preview
cratelens doctor
```

The first check runs CrateLens with the same dev and release profiles and strict waiver checks as CI.

```sh
python3 -B tools/check.py
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
```

[Foundation](.github/workflows/foundation.yml) compares the entire PR merge or push to `main` with its event base. When only ordinary, non-executable `.md` files change in `docs/` or at the root (`README.md`, `ROADMAP.md`, `AGENTS.md`), Quality can run alone. It checks whitespace, runs `python3 -B tests/wire_fixtures.py` and compares Keelume policy. Use a backslash for a Markdown hard break because `git diff --check` rejects trailing spaces. These runs produce no native evidence and cannot qualify a [release candidate](docs/native-candidate.md).

Changes to [the M1 contract](docs/m1-contract.md) always run the full suite because the CLI tests use its examples. Mixed changes, Git binary diffs, case collisions and uncertain comparisons also get full checks. New paths with unusual names or more than 200 bytes go through native checkouts, including rename destinations.

On a full run, Quality checks formatting, linting, metadata, CI routing and release behavior. CrateLens and four native jobs then run in parallel. Each platform checks its working tree against the commit, builds the CLI and exercises [compatibility and exchange](docs/conformance.md), ref races, recovery, Git comparisons and the recorded handoff. The handoff replay requires full Git history and a Git executable that supports `--no-lazy-fetch`.

Run `python3 -B tests/ci_scope.py` and `python3 -B tests/release_cases.py` with Python 3.11 or later to check routing, source and version selection, and publication offline. For the optional offline Lean model, run `python3 tools/check.py --lean` after installing the pinned Lean toolchain, or select an executable with `--lean PATH`.

For a change to shipped behavior, review the [commitment inventory](docs/commitment-coverage.md). Foundation uses [Keelume 4.1.0](docs/keelume.md) to compare selected Linux x64 results with the accepted policy. This advisory check requires no local installation.

## Project documents

[Local workload measurements](docs/workload.md) | [Failure recovery](docs/recovery.md#failure-boundaries) | [Offline proof scope](docs/lean.md)

[Engineering roadmap](ROADMAP.md) | [M1 protocol contract (Draft 2)](docs/m1-contract.md) | [M2 implementation plan](docs/m2-implementation-plan.md) | [M2.5 hardening plan](docs/m2-5-hardening-plan.md) | [M3 history reads](docs/m3-history-reads.md) | [Cross-application design](docs/cross-application.md) | [Lean model](proofs/TreeAdmission.lean) | [Architecture rules](cratelens.toml)
