# M2 implementation plan

**Deliver one Git handoff.** Alex shares a decision. Blair challenges that exact revision. A reader who knows only Alex's coordinate can find Blair's objection. After the cited file changes, the reader can identify the decision that used it and open the old passage. A second client must be able to recover the same facts from the exchanged events and Git history.

Start from M1 Draft 2 at `55e353c`. The repository at that commit contains the contract, dependency checker and Lean model. The Rust product, checks against its compiled modules, and release artifacts are M2 deliverables. The wire examples and error precedence in M1 are the reference for this plan. [M1 contract](m1-contract.md) | [Roadmap](../ROADMAP.md) | [Repository language](../AGENTS.md)

## Four implementation decisions

| Decision | Behavior two clients can rely on |
|---|---|
| D1. Brief traversal | At one visible SQLite read snapshot, collect each current head's own anchors and the anchors on each exact revision it directly `cites`. Stop there. Attach incoming `verifies` and `contradicts` from current review heads addressing the exact decision. Preserve the reporting head on forks. Deduplicate a finding by reporting head, evidence coordinate and full anchor (target and pin). A reverse lookup by path must find the same rows. An unavailable citation retains its coordinate and unresolved status. Collect the evidence and reviews before closing the snapshot, then compare against one resolved Git commit. |
| D2. Annotation keys and anchors | M2 makes M1's term "namespaced" precise for the immediate members of `annotations`. Each name is `<namespace>/<key>`, with each component matching `[a-z][a-z0-9_-]*` in full. Nested names follow the general nonempty visible-ASCII rule. Record this clarification in the protocol documentation alongside its first fixture and implementation. Preserve unfamiliar valid kinds and annotation values in the canonical bytes. If present, `core/anchors` is an array of records with a `target` object, a nonempty string `target.scheme` and an `at` object. Preserve unfamiliar schemes as canonical data. Only registered schemes enter automatic matching. Validate a declared `git-path` fully. The model validates `lines` shape and range. The Git producer checks the last line exists. Offline event exchange needs no Git access. |
| D3. Forked aliases | Match a string annotation on **any** visible current head by exact decoded value, preserving Unicode without normalization. Other value types cannot match. Return each permanent object key once, sorted bytewise by `origin_store_id`, then `object_ulid`. |
| D4. Control requests | Events, CAS and alias lookup share a lexical JSON decoder. Each operation validates its own schema and event readers report an unsupported body format explicitly. Wire-level `ref_key` accepts every nonempty string. `refs/work/restore` illustrates a CLI naming convention. One store authority owns a receipt namespace across all its ref keys. Use the CAS order below. |

Draft 2 reserves a string value for `brief/alias`. The event decoder enforces that published type. Review ownership of application-specific annotations when another consumer needs a different interpretation. Preserve compatibility with existing events. Each `core/anchors` record requires `target` and `at`. The reader preserves extra outer metadata in the canonical event. For a registered Git anchor, matching uses the validated target and pin fields. Additional outer metadata has no effect on that match.

## Architecture and pull-request acceptance

The CLI depends on the store and model. The store depends on the model. The CLI root orchestrates. The store owns admission, persistence and queries. The model handles wire values and pure rules with `no_std` and `alloc`. The Git adapter owns repository I/O. Acceptance of a review, task assignment, ranking and notification belong to consuming clients. A client can display a file change and Blair's objection together. A person or application decides whether the objection still holds.

| Required rule | Implementation and acceptance |
|---|---|
| 1. Keep SQLite behind the store API | Public operations use domain inputs, results and `StoreError`. Keep SQLite connections, transactions, row types and `rusqlite::Error` private, including re-exports, public enum payloads and type aliases. Gate this single crate's exported signatures in the existing CI audit, checking the resolved public types for SQLite exposure, including through aliases. Private storage fields and implementation calls may use SQLite. Review API changes using the public signatures. The current module-direction check alone does not establish this property. Read the relevant ancestry inside the transaction and give a pure Rust function the graph data for cycle and merge-antichain checks. The same admission rules apply to any future backend. |
| 2. Keep CLI responsibilities separate | `input.rs` parses arguments and collects request bytes. `client.rs` coordinates requests. The Git adapter reads Git objects and `brief.rs` assembles a report from the store snapshot and observed paths. `main.rs` wires commands and renders results. Keep SQL out of the Git reader and Git processes out of the store. Review files over 450 lines, or 200 lines for `main.rs`. Both limits are advisory. |
| 3. Share protocol fixtures across languages | With the first production consumer, create `fixtures/event-2-draft/{valid,invalid,cas}/`. Store raw wire inputs, expected canonical bytes or digests, and expected replies as data usable by Rust, Python or another client. Preserve malformed inputs as raw text. Key linked examples by S1, D1, R1 and R2. Keep expected results independent of the code under test. A small second-language reader can extract the documented bodies and digest labels, verify these four vectors independently, and compare them to the same fixtures in CI. For CAS traces record the initial state, input, reply and final state. For a change in observable protocol semantics, include the contract change, corresponding fixture and implementation in one PR. Pin released vectors to their format. Reserve `fixtures/v1/` for an explicitly adopted v1. |
| 4. Keep two replaceable boundaries | The first is the store facade. The CLI uses `trail-model` directly for coordinates, Git anchors and lexical input validation. The second is a narrow `GitReader` that exposes the Git observations used by the client. Use real Git for the handoff. Brief assembly can consume values already read. Add a trait only where a caller needs substitution. Introduce other extension points when an application needs them. |
| 5. Require checks on pull requests | Foundation runs on pull requests and pushes to `main`. [Documentation-only changes](../README.md#contributor-checks) can take a lighter path through Quality. Full runs check formatting, linting and offline release behavior. Four native jobs cover the workspace, fixture comparisons, two-process CAS, index rebuilds and a recorded Git handoff with full history. CrateLens audits the compiled architecture. The six check names match branch protection. |

Run formatting and Clippy with the pinned Rust toolchain. Exercise the workspace and the CLI integration suites on macOS Apple Silicon, Linux GNU on x86-64 and ARM64, and Windows x64 MSVC. Use Git pull requests and the Foundation checks for acceptance. [Foundation workflow](../.github/workflows/foundation.yml)

### Production architecture rules

After [installing CrateLens](../README.md#contributor-checks), run `python3 -B tools/check.py` from the repository root. The [architecture rules](../cratelens.toml) check both dev and release builds for dependency direction, module cycles, model independence from `std`, FFI and unused production code. Cargo manifests own dependency details. Each crate uses `#![forbid(unsafe_code)]`.

Within the workspace, only `trail_store` may reference SQLite directly. Its public API must keep SQLite types private, including through aliases and hidden exports. Only `trail::git_tree` may use `std::process::Command`, keeping Git invocation and checkout isolation together.

Production code constructs `Event` in `trail_model::event::decode_value` after validation. One store test helper constructs synthetic events to exercise cycles and conflicting bytes under the same revision ID. CrateLens checks construction sites in the selected builds. Later field mutations and platform branches excluded from those builds fall outside this check. Protocol tests still need to verify validation and revision hashing.

## Production work packages

### WP1. Model, workspace and first required checks

Create the three packages and commit the lockfile with the real model. Recognize the eight required event fields, full coordinates, exact edge verbs, complete revision snapshots and lexical restrictions in M1. The decoder must see original number tokens and all decoded member names before a host value or map can erase spelling or duplicate keys. Reject duplicate decoded keys, invalid Unicode and noncanonical or out-of-range numbers. Canonicalize with RFC 8785, retain array order, preserve string values, then hash the body's UTF-8 bytes. Choose the smallest parser that satisfies these properties. A local implementation resource limit should be reported as such. [Wire rules and four linked examples](m1-contract.md) | [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785)

Use the four M1 vectors for working output. Include the failure cases where ordinary decoding loses information, such as `"a"` and `"\u0061"` in the same object, or `-0` and `1e0`. Use escaped code points for Unicode examples in repository fixtures. Close WP1 with a working store entry point and the first ref-to-event target lookup from WP2. Run the architecture rules against that production slice.

### WP2. Atomic event exchange, refs and query projections

**Packet.** Use a versioned outer JSON object with exactly `format` and `events`. For M2 use `"format":"trail-core/packet/1"` and an array of records, each with exactly `revision_id` and `body`. The body is the M1 event object. Import accepts any record order and an empty array. Export emits one such packet from a single read snapshot, sorted by revision ID. Recompute and check every claimed ID. Reject an unsupported packet format explicitly. The packet format is an M2 transport decision and stays outside the event hash. Exchange immutable events, including their original object identities. A receiving authority keeps its own refs and receipts. An optional orphan-branch transport can later carry these same events.

**Store.** Canonical event bytes are authoritative for revision history. The authority also persists its store identity, current refs (including a cleared ref's generation) and accepted CAS receipts. Establish uniqueness for event IDs and one creation per permanent object key. Parent, root, head, edge, Git-anchor and string-annotation rows are derivable from verified event bodies. Index reverse edges by the full destination coordinate, Git anchors by logical target, and exact string annotations by key and value joined to current heads. Preserve unknown annotations in the body even if they have no projection.

**Admission.** Parse and hash before acquiring the writer lock where possible. In one SQLite write transaction, validate all state-dependent rules over stored events plus the whole packet. Deduplicate verified identical bytes. Reject two distinct roots, a missing or cross-object parent, a kind change, a cycle, or merge parents related by ancestry. Edges may pin an unavailable external revision. Store the novel events in topological order and update derived rows atomically. Concurrent revisions of an old parent can produce multiple heads. A bad record rolls back the whole packet. Altering a body while retaining its old claimed ID exercises digest verification. A true SHA-256 collision is a separate same-ID/different-verified-bytes rejection.

**CAS.** Check the request shape first (`invalid_request`). Within one serialized write transaction, check the receipt at `(caller, request_id)` across all ref keys. Identical decoded intent returns its original receipt. A changed key, target or expected generation yields `request_id_conflict`. For a fresh request, check generation (`generation_conflict`), full target existence when non-null (`target_not_found`), then the safe-integer limit (`generation_exhausted`). Advance the generation and write the ref and its receipt atomically. Clearing also advances. A rejection leaves the request ID available. Surface SQLite busy, I/O and permission failures separately from wire conflicts.

The SQLite store enumerates persisted ancestors using a recursive query. Rust checks the resulting ancestor set for related merge parents and orders packet-local events. A different storage backend must provide the same ancestor relation.

**Recovery.** Check the schema version and local authority before journal changes. Only new stores and recognized unversioned stores may initialize empty ref tables. Missing durable tables in a current store require a backup. Use WAL on supported local filesystems and provide an explicit rollback-journal configuration where required. Keep read snapshots short and document checkpoint behavior under a long-lived reader.

The Rust API provides `Store::backup` for consistent snapshots including committed WAL state and `Store::rebuild_indexes` for derived projections. The [recovery tests](../crates/trail-store/src/recovery.rs) compare heads, aliases, incoming edges, anchors and brief facts, then verify that events, local refs and receipts survive. [M2.5](m2-5-hardening-plan.md#p0---integrity-and-recovery) adds operator workflows and failure tests to the plan. M3 covers durable cursors and incremental reads.

WP2 is ready when the production import path accepts a reordered ancestry-complete packet, rejects an invalid packet atomically, and returns both keys for the shared alias. Run M1's claim/clear/reclaim sequence and one two-process race on a real database. With time for both writers to acquire the lock, exactly one fresh request at the same generation succeeds. The other sees the new generation. Reopen the store and replay the winner's receipt.

### WP3. Git reader and the first client

Use a Git subprocess that accepts the global `--no-lazy-fetch` option. Probe the **selected executable** with `git --no-lazy-fetch --version`. Apply `--no-lazy-fetch` and `--no-replace-objects` to reads, including identity binding. An environment variable alone can be silently ignored by an older Git. Pass arguments separately and clear inherited repository and object database overrides before selecting a checkout. If Git is unavailable or lacks the option, report the prerequisite on Git operations. Event and ref operations remain available. [Git global options](https://git-scm.com/docs/git) | [Object access](https://git-scm.com/docs/git-cat-file)

Bind a repository using the regular tracked blob at `.trail/repo-id` in an immutable binding commit (default to the checked-out HEAD resolved once). Apply M1's exact UUID and newline rules. A custodian may supply an explicit binding when the declaration is known to be absent, including for an unborn repository. If both declarations exist they must agree. Report an unreadable, malformed or conflicting declaration distinctly from an absent one. `repo init` can write the declaration for the custodian to commit. Staged and working-tree versions do not set the reader's identity.

Read one list of projected anchors per resolved revision and close the SQLite snapshot. Select anchors for the bound repository by exact logical target. Observe each distinct compatible path once per report. Compare every historical pin separately, including pins at the same path with different blobs. Read the storage object format and classify mismatching pins before resolving the comparison selector. For matching pins, resolve the selected commit once with `rev-parse --verify --quiet --end-of-options '<selector>^{commit}'` and reuse the immutable result throughout the brief. Reuse the binding commit when it is also the selected snapshot. Walk canonical Git trees with `cat-file tree <oid>`. Each entry carries an octal mode, a space, the raw name up to NUL and a binary OID of 20 or 32 bytes. Match path components as exact bytes. An unrelated non-UTF-8 sibling is harmless. A requested name that cannot be represented in the wire path yields `unsupported_path_encoding`. [Revision parsing](https://git-scm.com/docs/git-rev-parse)

| Observation | Result |
|---|---|
| Pin object format differs from the bound repository | `object_format_mismatch` |
| The comparison selector fails to resolve to an available commit | `commit_unavailable` |
| A required root tree, subtree or blob is unavailable for the operation | `object_unavailable` |
| A successfully read tree lacks the requested component | `path_missing` |
| A non-tree blocks traversal, or the final entry is a symlink, directory or gitlink | `unsupported_entry_type`, including the offending component and type |
| Regular file (`100644` or `100755`) with the pinned blob ID | `file_unchanged`, including an executable-bit-only change |
| Regular file with a different blob ID | `file_changed`, even if only lines outside the citation changed |

Entry comparison requires the blob ID in the tree. Opening a passage also needs the original blob bytes. Walk the pinned commit and path, verify its mode and blob ID, then read the blob. For ranged pins count LF-delimited lines and include a nonempty unterminated last line. Ignore the index and working tree. Report process, permission or corruption errors as operational failures. An unavailable object does not establish the absence of a path.

| CLI surface | What it delivers |
|---|---|
| `trail init`, `trail repo init` | Create a local store identity and, separately, a custodian-controlled Git identity declaration. |
| `trail event` with `ingest`, `get`, `incoming`, `import` or `export` | Exchange packets, read exact coordinates or current heads, and find incoming pinned relationships starting with the original coordinate. |
| `trail ref get`, `trail ref cas`, `trail alias lookup` | Read or conditionally publish through a local authority and resolve a readable name to its sorted object keys. |
| `trail brief` with `source`, `decide` or `review` | Create a pinned source, decision or attributed review. A revision uses its parent's permanent key and supplies a full new snapshot. |
| `trail brief check`, `trail brief open` | Assemble current findings by coordinate or path at the selected commit, or read the exact passage from a historical pin. |

Machine output exposes the reporting head, evidence coordinate, target, pin, comparison commit where resolved, file result, and review coordinates, authors and stances. Exercise the seven outcomes through the production reader on Git objects. Keep the case of a missing subtree distinct from a deleted path. Include one changed source still cited at its old revision and a fork where only one decision head retains that citation. An import into a fresh store with the same binding and commit must reproduce those facts independent of local row IDs, clocks and presentation.

Use a separate reader to reconstruct the decision body, reporting heads, exact cited revisions, attributed reviews and target pins from the exported packet. It reads the Git objects itself and returns the original passage bytes. Compare both complete observations at the same cut, then reuse the reader on the real handoff. [Independent readback contract](independent-reader.md)

### WP4. Real handoff and wire freeze

Use the production client on one real handoff with an actual repository history. Start with the shared decision coordinate, discover the review, locate the changed evidence and reopen the historical lines. Record the inputs, steps, first result the reader could act on, elapsed time and any point where the reader needed information outside the tool. The illustrative Git OIDs in the four M1 vectors are for byte verification. Generate separate events from the real commits and blobs for the handoff. Report timings as one observation.

Keep the published Draft 2 examples and digests addressable. The format tag participates in every hash. If a release adopts `trail-core/event/1`, publish separate versioned fixtures, generate S1, D1, R1 and R2 in dependency order, and update all affected edge, parent and sample CAS target coordinates in the new examples. Record which formats the candidate reads and writes. A release decision cannot silently relabel an existing event, pin or receipt.

Complete the real replay and independent readback before the wire choice. Record the binding commit separately when the receiver checks a different comparison commit. [Observed handoff and format decision](git-handoff.md)

### WP5. Package the verified candidate

Build all four native archives from the verified commit with locked dependencies and bundled SQLite. Ship the binary and license, relocate each extracted archive and exercise event exchange, an exact read and ref publication on the native runner. Collect SHA-256 digests for the four archives before publication. [Packaging and receiving checks](native-candidate.md#hosted-candidates-and-releases)

## Estimate and later milestones

| Work package | Engineering days for one engineer familiar with Rust, SQLite and Git |
|---|---:|
| WP1. Workspace, wire model and CI | 2-3 |
| WP2. Store, CAS and projections | 3-4 |
| WP3. Git reader and brief | 3-4 |
| WP4. Real handoff and freeze decision | 1-2 |
| Local handoff subtotal | **9-13** |
| Original three-host packaging estimate | 4-6, assuming three native runners |

These estimates describe the original plan. Current packaging acceptance follows the revised WP5 scope above. GitHub reports formatting and linting, native tests and architecture checks on pull requests. The repository settings define which checks a merge requires.

The [M2.5 plan](m2-5-hardening-plan.md) protects compatibility, recovery and reproducible captures alongside downstream development. New projections can index facts already present in history. A later migration cannot reconstruct a store's unrecorded admission order. Use the [M3 plan](m3-history-reads.md) for stable reads and incremental updates. Select [cross-application cases](cross-application.md#when-to-use-each-case) and [M4 arbitration](../ROADMAP.md#when-to-expand) independently.
