# trail-core

trail-core is a Rust core for tools that exchange immutable revisions and publish decisions through named references. It stores immutable Draft 2 events in SQLite, exchanges them as atomic packets, and publishes local named refs with compare-and-swap.

[Engineering roadmap](ROADMAP.md) | [M1 protocol contract (Draft 2)](docs/m1-contract.md) | [M2 implementation plan](docs/m2-implementation-plan.md) | [Cross-application contract](docs/cross-application.md) | [Lean model](proofs/TreeAdmission.lean) | [Rust dependency checker](tools/architecture/keelume/README.md)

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

New local stores use SQLite WAL. Use `init --journal delete` to select rollback journaling. In WAL mode an open snapshot can postpone checkpoint progress and allow the WAL file to grow. The store API can back up a consistent snapshot to a fresh destination and rebuild its derived indexes from immutable history. A backup includes the local authority, ref generations and receipts.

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

The coordinate report lists the object's current heads, exact review targets and authors, directly cited evidence, and unresolved direct citations. A path report finds the heads that still rely on a matching pin. Each evidence row includes `target` and `at`. Pass those two fields together as `anchor.json` to read the original bytes. A file change concerns the entire blob, including changes outside the cited lines. The event packet and immutable Git objects also suffice to [reconstruct the handoff independently](docs/independent-reader.md).

Read the [observed contract handoff and candidate format decision](docs/git-handoff.md) for an example using this repository's own Git history.

## Native candidate

The manual native workflow packages macOS arm64, Linux x86-64 GNU and Windows x64 MSVC from one verified commit on `main`. Its default run produces downloadable candidates and a version preview. Maintainers can select publication to attach the three archives and their SHA-256 checksums to a single GitHub Release. Extract your archive and run `trail --help`. The executable includes SQLite. Git handoffs need a local Git that accepts `--no-lazy-fetch`. [Run the workflow and choose a version increment](docs/native-candidate.md#hosted-candidates-and-releases)

## Contributor checks

Run `python3 tools/check.py` for the architecture policy checks. Add `--lean` to also audit the model with the pinned Lean toolchain. Use `--lean PATH` to select a specific Lean executable.

Use the pinned Rust toolchain for formatting, Clippy and workspace tests. The architecture audit runs with the matching `rustc-dev` component on its macOS arm64 runner. CI counts physical lines in tracked production Rust sources. `src/main.rs` has a hard limit of 200. If another handwritten production Rust file exceeds 450 lines, explain its responsibilities and whether to split it in the pull request.
