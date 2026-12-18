# trail-core roadmap

trail-core preserves immutable revisions, exchanges them across stores and lets a named authority publish a decision through a ref. The first client, `trail brief`, follows a decision back to a Git file and the review of that exact decision.

**[Fixed reads and incremental recovery](docs/event-pages.md) are available.** An agent can finish reading the same history after another writer adds evidence. A second reader can discover what changed without starting over. The [reference cases](tests/history_reads.py) establish the answers using complete event packets.

Use the [M1–M3 inventory](docs/commitment-coverage.md) to find the native checks behind each promise. The [Keelume rollout](docs/keelume.md) adds advisory comparisons to development and review. Prioritize historical data and compatibility before considering required checks. Keep enforcement decisions separate from new application features.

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

**M3-A through M3-E are complete for selected local event cuts.** The [reconstruction cases](docs/m3-history-reads.md#what-can-a-new-reader-recover) and [upgrade rehearsal](docs/conformance.md#rehearse-an-upgrade) exercise that scope. The [measurements](docs/catch-up-cost.md) describe local workloads. A reader can recover an earlier edition by its exact coordinate. Applications determine what each agent may see, what it received and how it responds to a correction.

| Priority | Work | Acceptance |
|---|---|---|
| P0 | M3-A. Define history coverage | Decide which [intermediate states](docs/admission-order.md#same-revisions-different-commits) must be recoverable before collecting irreplaceable records. Document the baseline, atomic boundaries, time semantics and gaps. |
| P0 | M3-B. Bound reads at a fixed cut | Pages and details agree with one retained snapshot, including forks and unresolved citations. Distinguish an empty result, an unfinished read and an item too large to return. |
| P0 | M3-C. Discover changes and resume | Compare catch-up with full replay. Where ordered history is promised, verify each retained commit as well. After a gap or divergent restore, rebuild from a fresh baseline and identify any lost coverage. |
| P0 | M3-D. Measure shared and individual histories | Start [synthetic workloads](docs/workload.md#many-agents-sharing-evidence) early. Measure exact reads, incoming citations, updates and recovery before choosing batch APIs, indexes or storage changes. |
| P0 | M3-E. Check compatibility and reconstruction | Replay [published formats](docs/conformance.md#read-and-write-matrix) at original coordinates. Resume saved reads across compatible builds. Recreate a view from permitted inputs and report missing evidence. Stop obsolete WP-01 writers before migration. |
| P1 | Evaluate two independent additions | [Keep single-pin reads for now](docs/catch-up-cost.md#should-exact-reads-be-batched). An authorized caller can [inspect a lost CAS reply](docs/recovery.md#inspect-a-lost-cas-reply) without attempting a write. |

Use the [two-reader exercise](docs/m3-history-reads.md#two-readers-one-correction) and [incremental checks](tests/event_changes.py) as controls for measurement and compatibility. Cursors remain opaque to callers.

## M3.5 - Scalability and operational validation

**Provisional.** How much history can a local store retain while writers keep making progress and a reader can still recover on time? The [validation plan](docs/m3-5-validation-plan.md) combines capacity, concurrent access and heavily cited revisions in one workload. It sets no capacity guarantee or release requirement.

1. **Measure capacity.** Grow the retained history in stages. Measure disk use, peak memory and recovery time, especially during full integrity checks.
2. **Mix reads and writes.** Submit distinct updates while other clients capture cuts, read exact revisions and look up incoming citations. Measure how capture affects other writers.
3. **Optimize only a demonstrated bottleneck.** Compare repeatable results with a consumer's budget. Prefer a local change that preserves the API, formats and architecture. Keeping the implementation unchanged is a valid outcome.

Measure retention costs before considering archives. Applications coordinate their own saves and retries. M4 still has its own [trigger](#when-to-expand).

## When to expand

These are independent triggers. A small team can need arbitration before incremental sync. A large community can exchange evidence through pull requests while retaining separate publishing authorities.

| Trigger | Next decision |
|---|---|
| X1–X7 - A workflow needs behavior beyond the current contract | Select the relevant [cross-application cases](docs/cross-application.md#when-to-use-each-case). A second application provides evidence for shared semantics. Reserve a full interoperability claim for all seven cases on the named protocol and deployment. |
| X8–X12 - Readers differ in observations, timing, workload or recovery needs | Use the [candidate cases](docs/cross-application.md#candidate-cases-for-m3) to expose a concrete gap. They leave the seven interoperability criteria unchanged. |
| X13–X15 - A reader asks why a decision changed or how a different input would affect it | Test [execution records, competing explanations and controlled comparisons](docs/cross-application.md#x13-causal-provenance) with existing revisions and links. Applications run the experiments and assess causal claims. |
| A workflow needs more than the M3 read contract | Use [concrete examples](docs/cross-application.md#what-stays-with-the-application) to test source identity, affected records, disclosure and write preconditions. Show where the existing primitives fall short before extending the wire format. |
| M4 - Independent machines must arbitrate the same claim or external effect | Identify the authority and test competing writers. Introduce leases only when timed takeover is necessary and the destination can reject an expired holder. Select the backend and measure useful completions under the observed failures. |

Applications own domain types, evidence thresholds, adoption, task selection, ranking and notifications. Keep proposed hierarchy, dependency, supersession and target equivalence rules in the [cross-application design](docs/cross-application.md) until a concrete example distinguishes the alternatives. The [original M2 estimates](docs/m2-implementation-plan.md#estimate-and-later-milestones) describe the first handoff only.
