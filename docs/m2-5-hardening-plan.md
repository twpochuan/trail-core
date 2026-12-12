# M2.5 hardening plan

[Roadmap](../ROADMAP.md) · [M1 contract](m1-contract.md) · [M2 implementation](m2-implementation-plan.md) · [Cross-application cases](cross-application.md#when-to-use-each-case)

M2.5 protects the behavior already used by the first Git handoff. P0 now includes [reusable conformance cases](conformance.md), [retained observations and separate adoption](independent-reader.md) and [verified recovery](recovery.md). P1 measures reliability and tests possible extensions without committing consumers to a storage backend or transport.

## P0 - Compatibility and conformance

Keep valid `trail-core/event/2-draft` histories readable at their original coordinates. Preserve the [published canonical bytes and digests](../fixtures/event-2-draft/valid) and the [recorded Git handoff](git-handoff.md). The format tag participates in the digest. A new encoding needs its own tagged examples and explicit read and write support. Version event bodies, packet envelopes, local schemas and release packages independently.

Turn the existing [wire examples](../tests/wire_fixtures.py) and [store tests](../tests/store_exchange.py) into reusable cases that a third party can run without copying the production implementation. Record raw inputs and independently determined expected results. Include the contract, fixtures and consumer checks in the same PR when changing observable behavior.

| Check | Acceptance evidence |
|---|---|
| Wire compatibility | Publish a read/write matrix for supported formats. Compare canonical bytes and IDs across Rust and an independent reader. Retain invalid inputs as raw bytes so duplicate keys, unsupported formats, invalid Unicode and numeric spellings exercise the decoder. |
| Exchange | Generate compatible histories with forks, merges, unfamiliar annotations, ambiguous aliases and unresolved citations. Vary record order, resend packets, split at valid parent boundaries and forward through three stores. Compare event sets, heads, incoming edges, aliases, pins and brief results before and after rebuilding indexes. |
| Rejection | Mix a valid new event with a bad digest, a conflicting creation or a missing parent in separate trials. Verify that rejection leaves the store unchanged. In a separate successful import, keep a citation to an unavailable revision and resolve it when the exact target arrives. |
| Local CAS | Store the initial state, ordered requests, expected replies and final state as data. Cover claim, clear, reclaim, stale generations, replay after reopening, request ID reuse with changed intent and competing writers. Check that one fresh writer wins at the observed generation and that replay of a prior success leaves the new state intact. |

Compare the same visible inputs and authorities in each run. Equality of event sets says nothing about the order in which a particular store learned of those events.

## P0 - Capture a reproducible handoff

A reviewer approves a change on Monday. An objection arrives on Tuesday and targets Monday's exact revision. The revision and Git commit can stay identical while the list of visible reviews changes. A later export cannot tell the reviewer which objections were available on Monday.

Use the [independent reader inputs](independent-reader.md) as the starting point. Specify a capture procedure and check the following observations.

| Question | Retain at capture time |
|---|---|
| Which events were visible? | An ancestry-complete packet for the permitted scope, or an immutable description that can reconstruct the same set from retained events. Record the exact decision coordinate. |
| Which file did the reader compare and open? | Repository UUID, binding and comparison commit IDs, event pins and access to the required Git objects. A packet contains the pins. The Git object database supplies the bytes. |
| Which revision did the application adopt, and why? | When replaying an application decision, retain the adopting authority, exact adopted coordinates, visibility scope, applicable policy version and inputs needed for that decision. Keep these records within the authorized scope. |

**Acceptance test.** Give two stores the same decision and Git inputs. Deliver the review to only one store and capture both views. Deliver it to the second store and confirm that the final packets agree. From the earlier captures, reproduce one report with the review and one without it. Check the original passage bytes and the reporting heads. If a client claims to reproduce adoption, include a case where it adopted an older revision even though another head was visible.

**Decide before promising arbitrary historical reads.** Retained captures cover selected observations. If a deployment needs to reconstruct every local admission boundary, record atomic batches within that authority from a documented starting point, including any relevant policy or ref changes. State the unknown range for older data. Revision hashes, ULID time prefixes and per-ref generations cannot recover local arrival order. The [M3 plan](m3-history-reads.md) uses these captures to test stable reads and resumption.

## P0 - Integrity and recovery

The [operator workflow](recovery.md) exposes `store check`, `store backup`, `store restore` and `store rebuild` with JSON outcomes. The [CLI scenarios](../tests/recovery.py) complement the [Rust recovery tests](../crates/trail-store/src/recovery.rs).

- Verify canonical event bytes and IDs, ancestry, local ref targets and the consistency of derived lookups. Distinguish damaged authoritative records from a rebuildable index. Report the scope of any check that could not finish.
- Restore a backup to a fresh location. Compare the authority ID, event set, heads, queries, ref generations and accepted receipts. Repeat with an active WAL reader, a rollback journal and a supported older schema. Refuse unsupported schemas without changing the store.
- Rebuild damaged projections and compare results after reopening. If durable records are missing, stop and direct the operator to a verified backup.
- A backup preserves authority state only through the snapshot. Test a restore after the original writer has issued another receipt. Before resuming publication, retire the old writer and reconcile any later updates to avoid reusing a generation. If the gap cannot be resolved, keep the restored copy isolated. For an independent writable peer, initialize a separate store and import authorized events.

## P0 - Authority and disclosure

The model records the actor named in an assertion. Hash validation identifies its content. The current store accepts structurally valid revisions, including a new head on an existing object. The receiving application controls who may submit revisions, who may approve them and which coordinates count as adopted.

**Before accepting external contributions**, test two receivers with different adoption choices. Importing the same permitted history must preserve both local decisions and their ref receipts. Include a self-attributed endorsement and a proposed revision that drops a citation. Neither may silently change the trusted decision. A client that follows all current heads needs an explicit adoption check for this workflow.

**Before handling restricted material**, identify the permitted history, stores, credentials, backups and outputs. Use synthetic inputs to test that a private reference leaves the public export unchanged. Keep sensitive originals requiring deletion in controlled storage. The full [X5 disclosure case](cross-application.md#seven-cross-application-conformance-cases) requires actual data flow across two configured trust domains.

## P1 - Reliability, measurement and independent checks

The [failure cases](recovery.md#failure-boundaries) and [Git walkthrough](git-exchange.md) run in the Linux x86-64 Foundation job. The [workload results](workload.md) describe a local synthetic history. The [Lean audit](lean.md) is offline and lists the assumptions and relevant implementation tests for each result.

| Work | What to demonstrate |
|---|---|
| Failure recovery | Interrupt ingestion, packet import, migration, ref updates, index rebuild and backup. Exercise write failures such as exhausted storage. On reopen, observe a complete state before or after each transaction. An interrupted backup must never be offered as a verified restore point. |
| Workload baselines | Provide reproducible generators for unrelated objects, deep revision chains, hot citations, many reviews, forks and merges, unresolved edges and duplicate transfers. Include concurrent readers and a writer. Record input shape, output counts and bytes, latency, peak memory and disk use for import, queries, full replay and index rebuild. Use downstream budgets to choose optimizations. |
| Lean | Extend the [existing model](../proofs/TreeAdmission.lean) to cover receipt replay, clear and reclaim, preservation of exact pins and set union of compatible histories. State availability and conflict assumptions. Pair each theorem with the production operation and a test that could reveal a mismatch. Keep proof checks offline and distinguish model results from guarantees about Rust or SQLite. |
| Git transport experiment | Publish a contributor walkthrough and run an isolated Git merge and replay in CI. Check the procedure below using an independent reader. |

### Git exchange experiment

Use a replaceable adapter. One option is to store one immutable event record per digest in a sharded directory. Leave repository layout, branching, batching and hosting choices open.

1. Start from a trusted base with a decision, a review of that revision and evidence at a retained Git commit. Preserve the base's adopted coordinate separately.
2. Submit two independent revisions of the decision from that same parent. Use separate files so Git can merge cleanly. Check filenames against computed event digests, assemble the incoming packet and validate it against the base in a fresh store.
3. Compare the merge with replay in both valid delivery orders. Expect two current heads in the brief and no inherited review on either. Find the original review with `event incoming ORIGIN ULID --rev ID` at the original coordinate. Keep the base adoption until an authorized change.
4. Replay the retained base packet against the candidate Git tree. Removing a citation on a proposed branch must leave the alert for the adopted version visible. Have another reader recover the original passage and both alternatives from the retained inputs. Repeat with a missing Git object and report the unavailable evidence explicitly.

Use pull requests and GitHub Actions for verification. Keep the fixtures and checks reproducible from this repository. Report the scope of each experiment separately from [M3 history reads](m3-history-reads.md), [M4 arbitration and full cross-application support](../ROADMAP.md#when-to-expand).
