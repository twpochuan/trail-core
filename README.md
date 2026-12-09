# trail-core

trail-core is a Rust core for tools that exchange immutable revisions and publish decisions through named references. The first production slice stores immutable Draft 2 events in a local SQLite database. Named ref updates and the Git brief follow in the next work packages.

[Engineering roadmap](ROADMAP.md) | [M1 protocol contract (Draft 2)](docs/m1-contract.md) | [M2 implementation plan](docs/m2-implementation-plan.md) | [Cross-application contract](docs/cross-application.md) | [Lean model](proofs/TreeAdmission.lean) | [Rust dependency checker](tools/architecture/keelume/README.md)

## Store and retrieve an event

Build with `cargo build --locked`. From the repository root, the following commands initialize a store, write the example source and read it back by exact coordinate. Ingest also accepts `-` for standard input. The returned coordinate contains the revision ID computed over the canonical event body.

```sh
target/debug/trail --store ./demo-store init
target/debug/trail --store ./demo-store event ingest fixtures/event-2-draft/valid/S1.json
target/debug/trail --store ./demo-store event get 11111111-1111-4111-8111-111111111111 01ARZ3NDEKTSV4RRFFQ69G5FAV --rev sha256:ed4c2e2fb7119c137e9405a5931e99be5be60ffdfeaaf2b44d2e7e684054e58a
```

The current CLI ingests one complete event body at a time. A revision uses the same permanent key and lists its parents. An exact read returns the canonical JSON body. The local decoder accepts up to 64 nested containers and reports `resource_limit` on deeper input. See the M2 plan for packet import, CAS and Git milestones.

## Contributor checks

Use the pinned Rust toolchain for formatting, Clippy and workspace tests. The architecture audit runs with the matching `rustc-dev` component on its macOS arm64 runner. CI counts physical lines in tracked production Rust sources. `src/main.rs` has a hard limit of 200. If another handwritten production Rust file exceeds 450 lines, explain its responsibilities and whether to split it in the pull request.
