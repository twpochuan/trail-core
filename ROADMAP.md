# trail-core roadmap

Revised December 8, 2026. The project is in protocol design. The first deliverable is a contract two independent readers can interpret. Production work begins with one real Git workflow. Packaging follows once that workflow works with a stable candidate.

## The first workflow

Alex records a decision based on a file in Git. Blair reviews it. When the project adopts a later commit, Alex wants to know which decisions deserve another look, what the reviewer said, and which file they both saw. The first client, `trail brief`, answers from facts published by the core. Clients choose what to prioritize and when to notify people.

Walk through five steps on paper. (1) Alex shares a permanent object ID and an exact revision. (2) Blair attaches an attributed review that either verifies or contradicts that revision. (3) With only Alex's original coordinate, another reader finds the review and its stance. (4) At a later adopted commit, the reader finds decisions citing the same Git path, flags changed evidence for review, and can still open the old evidence by its pin. (5) A replacement client reproduces those facts using the published format. For each step, record the input, result and deciding authority.

## M1 - The minimum contract

| Decision | First-release contract |
|---|---|
| Permanent identity | Use the immutable pair `(origin_store_id, object_ulid)` as the object primary key. Mint each object ULID once and preserve the originating store ID across copies and moves. Edges address this key and the relevant revision ID. Human-readable aliases such as `notes` live in namespaced annotations or local refs. Two stores may each have a `notes`. An ambiguous alias lookup returns the matching coordinates. Reject conflicting creation records for the same permanent key. |
| Revision identity and encoding | Identify an immutable revision as `sha256:<lowercase-hex>` over the UTF-8 bytes of its versioned event body canonicalized with JSON Canonicalization Scheme (RFC 8785). The body includes origin, parents, edges and annotations. Carry the derived ID outside the hashed body. Reject duplicate object keys, invalid Unicode and numbers outside the integer range from -(2^53 - 1) through 2^53 - 1. Numeric tokens use integer notation only. Reject fractions and exponents. Require nonempty visible ASCII member names (U+0021 through U+007E) throughout the body, JCS ordering of decoded names, and canonical integer tokens (including rejection of `-0`). Preserve Unicode string values without normalization. Keep array order. Require a sorted, unique array of parent revision IDs. Reject the same digest paired with different canonical bytes. [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) |
| First three relationships | `cites` runs from a citing record to the source revision, `verifies` from a review or evidence record to the revision it supports, and `contradicts` from an objection to the revision it challenges. All three pin an exact target revision in v1 and retain the author of the assertion. A correction keeps the earlier pin readable. A challenge can put a conclusion in dispute. A change to evidence behind a rejected approach can make it worth revisiting. Acceptance belongs to the client. Defer `parent`, `depends_on` and `supersedes` to the later cross-application scope. |
| Git anchors | Each entry in `core/anchors` has a stable `target` and an immutable `at`. The structured `target` contains the scheme, declared repository UUID and repository-relative UTF-8 path. The `at` record holds the Git object format, full commit and blob IDs, and optionally a line range such as 10-25 within that blob. Index by `target` across all commits. Open historical evidence using `at`. Repository identity survives a clone. The path is repo-relative and case-sensitive. Renames need an explicit mapping to connect the two logical targets. |
| Refs, release and leases | A named authority accepts a compare-and-swap (CAS) only at the observed generation. Clearing a ref with `target: null` also advances its generation. Replaying an accepted request with the same intent returns its original receipt. Reject unsupported control options explicitly. Add a lease only when a consumer needs timed takeover and the destination of the work can reject an expired holder. |
| SQLite and Git transport | Plan for SQLite WAL on supported local filesystems. Specify checkpoints, long-lived readers, consistent backups, and rollback-journal behavior where needed. WAL permits overlapping reads and writes with one writer at a time. An external Git adapter may store one immutable event per file under `events/ab/<hash>.jsonl` on a dedicated orphan branch. Import verifies identity and predecessors and preserves forks. Each ref retains its own authority. |

**How a brief finds changed evidence.** Resolve the selected Git revision (for example, `HEAD`) once to an immutable commit. At one history cut, compare the anchors on current heads and on exact source revisions cited by those heads. Retain separate findings for forked heads. Look up the requested `target` and compare the pinned blobs in the same Git object format. A new commit with the same blob leaves the file evidence current. A different blob marks the file evidence as changed, including when the edit is outside the cited lines. The client can then decide whether the cited passage or conclusion was affected. Report a missing path separately from an unavailable commit. Listing all k visible matches takes at least k result visits.

The M1 handoff includes the edge schema, four linked event bodies, a two-store alias lookup, Git comparison outcomes and the CAS contract. For a tree, name the authority that maintains the whole constraint. Two individually acyclic updates can form a cycle when combined. [M1 protocol contract, Draft 2](docs/m1-contract.md) | [Cross-application specification](docs/cross-application.md)

## M2 - The production core and its first client

| Order | Work | Deliverable |
|---|---|---|
| 1 | Create the Rust workspace and apply the retained one-way dependency checker to its actual modules. The CLI calls the store, and the store uses the pure model. | Create, revise and read an object by permanent ID and revision. Conditionally update or clear a ref. |
| 2 | Implement the three pinned relationships, event exchange and the Git anchor lookup for the first workflow. | From the original coordinate, retrieve a review and its stance. From a Git path, find records with changed file evidence and open the prior version. |
| 3 | Deliver the thin `trail brief` client against a real Git history. | Complete one handoff task and record the steps and time to the first actionable result. Use observed gaps to prioritize changes. |
| 4 | Once the contract settles, fix the encoding vectors and package one candidate for macOS arm64, Linux x86-64 and Windows x64 MSVC. | Each platform downloads its own artifact and completes the same write/read workflow. Record the source commit, input digest, artifact digest, size and dependencies. The Rust CLI may bundle SQLite C. Lean and C++ runtimes are excluded from the product. |

Use compilation and dependency checks as part of development. Exercise operations where a mistake could lose data or overwrite a decision, such as two writers competing at one generation. Installation checks start with a candidate package. Performance work follows a workload that affects a user. [Rust dependency checker](tools/architecture/keelume/README.md)

## Verification and expansion

The Lean model captures generation-based publication and acyclicity assumptions. Once the production CAS contract stabilizes, an offline proof tool can connect a theorem to a release entry point. Basic v1 can ship independently. Describe each formal guarantee at the level actually proved. [Lean model](proofs/TreeAdmission.lean)

| Trigger | Scope |
|---|---|
| A second independent application needs cross-store interoperability | Start X1-X7. Extend the first three relationships to all six, and add heterogeneous exchange, shared discovery, reversible alignment, local acceptance and trust-domain isolation. Claim full cross-application support when all seven behaviors hold for the specified deployment. |
| A reader needs to follow a long history | M3 adds fixed cuts, incremental reads, resumption after disconnection and rebuildable indexes. Set budgets from that reader's recovery workload. |
| Workers need cross-machine claims or large-scale coordination | M4 adds the required backend, leases and cross-machine arbitration. Measure active workers and useful completed work. Clients choose tasks, assignments and proposed merges. |

## Schedule

Allow **3-5 working days for the M1 contract** with one engineer familiar with Rust, SQLite and Git. Aim for a local version that supports the real Git workflow in **1-2 weeks**. Allow a provisional **4-6 engineering days** for packaging and essential checks once a buildable candidate and three native runners exist. Week three is a delivery review. A v1 decision depends on the integration and actual packages. Draft 2 is the M1 handoff for production implementation.
