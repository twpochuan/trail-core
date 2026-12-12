# trail-core roadmap

trail-core preserves immutable revisions, exchanges them across stores and lets a named authority publish a decision through a ref. The first client, `trail brief`, follows a decision back to a Git file and the review of that exact decision.

**Next up is [M3 design and acceptance](docs/m3-history-reads.md).** An agent needs to finish reading the same history after another writer adds evidence. A second reader needs to discover what changed without starting over. The [M2.5 hardening cases](docs/m2-5-hardening-plan.md) give us a full replay to compare against. The current CLI still uses complete event packets.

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

## M3 - Read a stable history and catch up

**Planning.** A reader following an investigation and a reader checking a decision both need the exact evidence they saw earlier. They can disagree about whether a correction warrants action. Test the shared read behavior first and keep that judgment in the application.

| Priority | Work | Acceptance |
|---|---|---|
| P0 | Decide which local history to retain | Define the starting point, atomic boundaries and gaps. Decide whether readers need [uncaptured states](docs/admission-order.md) before collecting irreplaceable records. |
| P0 | Read a fixed view within a budget | Pages and detail reads agree with one retained snapshot, including forks and unresolved citations. Readers can distinguish an empty result, an unfinished read and an item too large to return. |
| P0 | Discover changes and resume | A reader that disconnects, retries and catches up reaches the same state as a fresh replay. A divergent restore or a gap forces a new baseline. |
| P0 | Preserve compatibility | Replay the [published formats](docs/conformance.md#read-and-write-matrix) at their original coordinates. Define how older readers, stores and saved positions behave across upgrades. |
| P1 | Evaluate batch reads and read-only receipt lookup separately | Measure the cost of reading known revisions together. Show how an authorized caller could check a lost reply without attempting a write. |

Start with the [two-reader exercise](docs/m3-history-reads.md#two-readers-one-correction). Measure full replay, change discovery and recovery before choosing storage, indexes or a cursor format. The smallest useful contract must work without a second product installation or a migration of its data.

## When to expand

These are independent triggers. A small team can need arbitration before incremental sync. A large community can exchange evidence through pull requests while retaining separate publishing authorities.

| Trigger | Next decision |
|---|---|
| X1–X7 - A workflow needs behavior beyond the current contract | Select the relevant [cross-application cases](docs/cross-application.md#when-to-use-each-case). A second application provides evidence for shared semantics. Reserve a full interoperability claim for all seven cases on the named protocol and deployment. |
| A workflow needs more than the M3 read contract | Use [concrete examples](docs/cross-application.md#what-stays-with-the-application) to test source identity, affected records, disclosure and write preconditions. Show where the existing primitives fall short before extending the wire format. |
| M4 - Independent machines must arbitrate the same claim or external effect | Identify the authority and test competing writers. Introduce leases only when timed takeover is necessary and the destination can reject an expired holder. Select the backend and measure useful completions under the observed failures. |

Applications own domain types, evidence thresholds, adoption, task selection, ranking and notifications. Keep proposed hierarchy, dependency, supersession and target equivalence rules in the [cross-application design](docs/cross-application.md) until a concrete example distinguishes the alternatives. The [original M2 estimates](docs/m2-implementation-plan.md#estimate-and-later-milestones) describe the first handoff only.
