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

## Contributor checks

Use the pinned Rust toolchain for formatting, Clippy and workspace tests. The architecture audit runs with the matching `rustc-dev` component on its macOS arm64 runner. CI counts physical lines in tracked production Rust sources. `src/main.rs` has a hard limit of 200. If another handwritten production Rust file exceeds 450 lines, explain its responsibilities and whether to split it in the pull request.
