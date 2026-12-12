# trail-core roadmap

trail-core preserves immutable revisions, exchanges them across stores and lets a named authority publish a decision through a ref. The first client, `trail brief`, follows a decision back to a Git file and the review of that exact decision.

The [M2.5 hardening cases](docs/m2-5-hardening-plan.md) establish a baseline for downstream integration. The next step is to observe a real consumer. Record the workflow, permissions, workload and cost of replay before choosing any of the independent expansion triggers below.

## M1 - The minimum contract

The [M1 contract](docs/m1-contract.md) defines the wire rules. The [recorded handoff](docs/git-handoff.md#wire-decision) retained `trail-core/event/2-draft` for events and `trail-core/packet/1` for exchange. Keep valid historical data readable under its original format and preserve its meaning across releases.

| Invariant | What a reader can rely on |
|---|---|
| Identity | The permanent key is `(origin_store_id, object_ulid)`. A revision adds the SHA-256 digest of the versioned canonical body. Preserve the original key, Unicode values, canonical bytes and exact pins. Conflicting creations fail. Aliases can be ambiguous. |
| History | Revisions form a graph within one object. Preserve concurrent heads and old reads through corrections and merges. A merge names incomparable parents of that object. |
| Claims | `cites`, `verifies` and `contradicts` point from the assertion to an exact revision. A review of one revision gives no endorsement to its successor. Clients decide what to accept. |
| Exchange | Import a packet atomically. For compatible histories with all parents available, delivery order and duplicate delivery preserve the same event set. Preserve unresolved edge coordinates and unfamiliar data allowed by the format. |
| Publication | Within one authority, compare-and-swap (CAS) checks the observed generation. Clearing advances it. Retrying an accepted request with the same intent returns its original receipt. Event exchange leaves local refs and receipts with their authority. |

## M2 - Available today

Alex records a decision about a file. Blair reviews that revision. From Alex's coordinate, another reader can find the review, compare the cited file with a later commit and open the old passage. The [observed handoff](docs/git-handoff.md) and [independent reader](docs/independent-reader.md) demonstrate this workflow.

| Delivered | Scope |
|---|---|
| Rust libraries and CLI | The CLI calls the SQLite store and both use the pure model. [CrateLens rules](cratelens.toml) check those boundaries. The [M2 plan](docs/m2-implementation-plan.md) records the implementation and acceptance criteria. |
| Local recovery | The Rust API provides `Store::backup` and `Store::rebuild_indexes`. [Recovery tests](crates/trail-store/src/recovery.rs) cover WAL and rollback journals, reopening a backup and preserving local authority state. |
| Git evidence | The logical target is a declared repository UUID and an exact path. The pin records the object format, commit, blob and optional lines. A brief checks current heads and their direct citations. A change anywhere in the blob produces `file_changed`, even outside the cited lines. Renames need an explicit mapping. |
| Native verification | [Foundation](.github/workflows/foundation.yml) checks pull requests and pushes to main. The [manual candidate workflow](docs/native-candidate.md#hosted-candidates-and-releases) packages and exercises relocated archives on macOS Apple Silicon, Linux x86-64 and ARM64 GNU, and Windows x64 MSVC. |

## M2.5 - Core hardening and interoperability foundations

**Implemented and exercised locally.** The [conformance cases](docs/conformance.md), [capture procedure](docs/independent-reader.md) and [recovery workflow](docs/recovery.md) protect the existing contract and let a reader reconstruct a retained observation. The [interruption checks](docs/recovery.md#failure-boundaries), [measured workload](docs/workload.md), [Lean model](docs/lean.md) and [Git experiment](docs/git-exchange.md) have separate scopes. None establishes a deployment capacity or a cross-application policy.

| Priority | Work | Evidence of completion |
|---|---|---|
| P0 | Compatibility and exchange | Independent implementations can replay versioned examples, malformed inputs and CAS traces. Compatible histories survive reordering, forwarding, retries and index rebuilds. |
| P0 | Capture and recovery | Reproduce an earlier review from retained inputs. Restore the ref generations and receipts present at backup time. Identify gaps in the retained history. |
| P0 | Authority and disclosure | Demonstrate that accepting a packet cannot grant approval or write authority. Define the checks needed before accepting external submissions or handling restricted material. |
| P1 | Reliability and measurement | Exercise interrupted operations and measure representative workloads. Extend the [Lean model](proofs/TreeAdmission.lean) with explicit assumptions and relate the results to implementation tests. |
| P1 | Git exchange experiment | Let an independent contributor submit a scoped change and a second reader replay it. Test two cleanly merged Git branches that leave competing trail revisions. Keep the adapter replaceable. |

## When to expand

These are independent triggers. A small team can need arbitration before incremental sync. A large community can exchange evidence through pull requests while retaining separate publishing authorities.

| Trigger | Next decision |
|---|---|
| X1–X7 - A workflow needs behavior beyond the current contract | Select the relevant [cross-application cases](docs/cross-application.md#when-to-use-each-case). A second application provides evidence for shared semantics. Reserve a full interoperability claim for all seven cases on the named protocol and deployment. |
| M3 - A reader must page through a stable history, resume after disconnection or recover within a measured budget | Define durable cuts, incremental reads and resumption against that workload. Verify no omissions or duplicate effects across concurrent imports and retries. Choose cursor representation and storage after measuring full replay. |
| M4 - Independent machines must arbitrate the same claim or external effect | Identify the authority and test competing writers. Introduce leases only when timed takeover is necessary and the destination can reject an expired holder. Select the backend and measure useful completions under the observed failures. |

Applications own domain types, evidence thresholds, adoption, task selection, ranking and notifications. Keep proposed hierarchy, dependency, supersession and target equivalence rules in the [cross-application design](docs/cross-application.md) until a concrete example distinguishes the alternatives. The [original M2 estimates](docs/m2-implementation-plan.md#estimate-and-later-milestones) describe the first handoff only.
