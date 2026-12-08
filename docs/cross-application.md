# Cross-application exchange and path convergence

An exploration can succeed, fail, stall, be challenged, or become worth revisiting. Each path should remain readable at the revision and within the visibility scope in which it was recorded. A research tool can cite a test result and a release tool can use the same result as evidence. If the result changes, both tools can find the decisions that used it. Applications share revision identity, edge direction and observable results. Each application and its authority choose their own scoring, approval and notification rules.

**Scope.** This is a design specification. M1 defines a minimal contract and M2 delivers one real Git workflow. The seven cross-application cases apply when a second independent application needs cross-store interoperability. An event operation describes a change. A domain object's `Node.kind` identifies its type. An event's `parents` identify preceding revisions. A domain `parent` edge records a hierarchical relationship.

## What must survive composition

| Layer | Shared behavior | What readers compare |
|---|---|---|
| Immutable events | Stores authorized to exchange data preserve verifiable events, origin, unfamiliar domain data and existing citations. | Canonical event sets, original contents, pins and conflicts. Identical canonical content under the same revision ID can be deduplicated. Different content under the same revision ID requires rejection with the receiving state intact. |
| Path convergence | Independent applications can discover work through a shared external target or connect paths through an attributed, reversible alignment claim. | Each matching path, its revision and its visible provenance. Readers can reconstruct the view before and after an alignment. |
| Cross-application queries | Shared edge directions let a reader find dependents, challenges, endorsements and proposed successors, subject to revision and access scope. | At the same history cut, visibility, trust settings and policy version, compare the effective graph, changed premises and reasons to revisit decisions. These results support graph views, hierarchy traversal and review queues. |
| Policy and confidentiality | Each application declares the writes it controls. Only data permitted to coexist may enter the same physical store. Trust domains reference information approved for disclosure through read-only anchors. | Inspect immutable events, locally accepted claims and permitted disclosures separately. Endorsement, supersession and local write access require their own authority. |

**Identity.** An object's permanent key is the pair `(origin_store_id, object_ulid)`. Every store keeps that key when forwarding the object. Local names such as `notes` belong in annotations or local refs. An alias lookup may return several objects. An edge endpoint uses a permanent object key and, for a pinned relation, an exact revision ID. If distinct creations claim the same permanent key, report an origin conflict. Revision IDs use SHA-256 over the UTF-8 bytes of the RFC 8785 canonical JSON event body. The numeric domain is restricted to safe integers. Importers compare the content before deduplicating identical revision IDs. The contract defines collision handling even for identifiers with negligible collision probability.

**Exchange between unrelated stores.** Specify stable store identity, object origin, a supported outer packet format and the authority for each ref. Namespaces distinguish domain terms. Preserve and forward unknown application fields and edges intact. An unsupported outer protocol gets an explicit result. Two same-named refs from distinct authorities remain distinguishable unless an explicit decision reconciles them. Importing their events cannot create a single globally exclusive claim.

## Reserved relations

Six unqualified verbs have fixed directions. M1 defines `cites`, `verifies` and `contradicts` as revision-pinned relations for the first release. The other three verbs are reserved for later use. A deployment claiming full cross-application support must implement the observable behavior of all six. Readers may traverse an edge in reverse while preserving the recorded direction. A public graph interface and rebuildable indexes can provide these behaviors.

| Verb | Direction | Revision or structure | Reader behavior |
|---|---|---|---|
| `cites` | Citing record to source | Pin the exact source revision. | Open the source as cited. When a new version is adopted, list citations that still use an earlier one. |
| `verifies` | Evidence, test or approval to subject | Pin the exact revision verified and preserve the issuer and verification record. | List endorsements accepted locally for that revision. A new revision needs its own endorsement. |
| `contradicts` | Counterevidence or objection to challenged subject | Pin the exact challenged revision and retain who raised the objection. | Show the challenge and any affected paths. A dead end based on an external premise can become eligible for reassessment when that premise changes. Reopening the path as viable requires new evidence. |
| `parent` | Child to parent | The effective hierarchy must be acyclic. Forest configurations also permit at most one parent per child. | Expand subtrees and aggregate upwards. Applications decide whether archiving one object also archives its descendants. |
| `depends_on` | Downstream conclusion or work to upstream premise | Effective dependencies must be acyclic. The edge may carry a revision pin (`pin_edition`). Floating edges must distinguish the adopted version from concurrent candidates. | Starting at a corrected, withdrawn or challenged premise, return direct and indirect dependents, their paths, reasons and revisions. |
| `supersedes` | New object or merged result to predecessor | The effective supersession relation must be acyclic. | Navigate from an earlier object to its successors. Return the candidates or an explicit decision at a fork. Direct reads and existing pins still lead to the original. |

A `stale` reason identifies a specific change to the version previously used. An `impacted` result identifies a dependency path that warrants examination. Distinguish a revision, withdrawal, fork and objection. An unapplied draft or an objection that the local authority has yet to accept has a different effect from an adopted change. Conclusions reached by traversal remain subject to the reader's judgment.

Use `<namespace>/<verb>` for custom edges, such as `sre/escalated_to` and `game/unlocks`. Readers can preserve, exchange and display unfamiliar edges as neutral connections. Only recognized semantics participate in standard impact or cycle checks. Use a standard verb for a standard meaning and qualify it with annotations as needed, such as `legal/dependency_strength="binding"` on `depends_on`. A private synonym for a standard dependency would break cross-application discovery. An application can declare a mapping and provide examples to establish semantic equivalence. Name syntax alone cannot establish it.

**Offline cycle.** Two independent stores can each accept one locally valid edge, A to B and B to A. Making both effective creates a cycle. Preserve both verifiable intentions on import. A query of the effective graph must expose the conflict or return the designated authority's resolution, consistently across arrival orders. When an endpoint is invisible, the cycle check is inconclusive. Recording an intention and admitting an effective edge require distinguishable outcomes.

## Three ways to connect paths

An engineer and an agent may trace the same Git commit and report opposite results. A shared view should find both paths, including versions, origins, environments and outcomes. Seeing different environments may explain the discrepancy. Independence and reliability also depend on the inputs each participant used.

### Discover shared external targets

The reserved `core/anchors` annotation holds records with a logical `target` and a pinned `at` snapshot. For Git, `target` combines a stable repository ID and repository-relative path, for example `git-path://repo-a/docs/spec.md`. The `at` record contains the Git object hash algorithm, commit ID and blob ID, with an optional line range in that blob. A line range constrains the original citation. Index the logical target so a lookup for the path finds decisions across different commits.

For `trail brief`, resolve the same target in the adopted comparison snapshot, which may be a specified HEAD. Compare blob IDs within their object format. An unrelated commit that retains the blob leaves the cited file unchanged. A different blob flags a changed file for review, including when the change lies outside the pinned lines. A lookup failure, missing path or unknown adopted snapshot gets its own result. A rename needs an explicit path correspondence to connect the old target to the new one. Direct historical reads still use the recorded commit and pin.

The store's public reverse lookup returns matching objects, revisions, path entry points and visible origins. Objects with the same anchor keep their individual identities. Removing an anchor in a later revision affects the adopted view. A historic cut can still return the earlier match. The index can be rebuilt from authoritative events.

| Domain | Example target schemes | What determines equality |
|---|---|---|
| Software and issues | Git paths, `gh://<owner>/<repo>/issues/<n>`, `cve://<id>` | Git repository scope, path and scheme-specific normalization. Pins specify an object format and exact version or fragment. Matching filenames or line numbers alone cannot establish a shared snapshot. |
| Literature and life sciences | `doi://<id>`, `inchikey://<key>`, `clinvar://<variation-id>` | Issuing scheme, identifier type, allowed spelling and version granularity. A shared paper, a shared experiment and a shared edition are three separate claims. |
| Law, business and content | `lei://<id>`, `case://<id>`, `sha256://<content-digest>` | Case identifiers need jurisdiction and issuer. Content digests identify the algorithm and the bytes hashed. Store isolation applies to private and guessable targets. |

Specify case, escaping, fragments and version equivalence for each supported scheme. Preserve the original representation of an unknown scheme. Only registered equivalence rules enable automatic matching. Paginated lookup should avoid scanning unrelated events. Returning all k visible matches requires processing at least k entries. Record unrelated data volume, actual scans, match count and page completeness when assessing performance.

### Align independent paths through reversible claims

A person, embedding-based tool or language model may propose an alignment. Each claim has its own citable ID, author, rationale, scope and both endpoint revisions. When a new object succeeds earlier paths, give the `supersedes` assertion an identity and provide reverse navigation. When the claim asserts equivalence for a particular question, use an identifiable alignment marker with symmetric meaning. Its wire encoding belongs to the later cross-application contract. Both forms preserve original objects, revision histories and direct pins.

Withdrawal targets the exact original claim or edge revision. A participant may challenge it with `contradicts`. An authorized issuer may withdraw it. A challenge first makes the dispute visible. An accepted refutation or authorized withdrawal removes that claim's effect from the current alignment view. A reader can replay the groups at cuts before and after withdrawal. Another valid path between the same endpoints can keep the group connected. Reordering or regrouping must preserve historic direct citations. External actions taken in reliance on the old alignment may require separate handling.

### Preserve origin so readers can assess independence

Every node, revision and event carries traceable, immutable origin. Distinguish an object's creator from the author of a later revision. Import and forwarding preserve the original issuer and can record the intermediary and its upstream inputs. The origin record can express whether the principal is human or agent, its identity or organization, and relevant model, tool, execution environment and source references. Represent missing, unverifiable and access-redacted fields distinctly. Keep public identifiers or attestations separate from private identity details. Exports follow the trust domain's disclosure rules.

A query returns origin and visible upstream inputs for each path. Ten agents citing the same report still trace to one known test source. Different model families can share input data. Applications can weigh source diversity, independent witnesses and pinned `verifies` records. The core preserves the evidence and any remaining uncertainty.

## Namespaces, write rules and remote import

- Use `Node.kind=<namespace>/<type>` for domain types, `<namespace>/<key>` for annotations, and `refs/<namespace>/<subkey>` for named refs. The protocol reserves `core/*`, including `core/anchors`, `core/stale` and `core/policy_flag`. A client can supply a default prefix.
- Each hook declares the namespaces, object types or edge types it covers and its mode. An `enforce` hook rejects a violating local submission atomically. An `advisory` hook permits it and records an attributed, retrievable warning. Specify what happens when matching information is missing, execution fails or a deadline expires. Applications own their domain rules and eligibility lists.
- For a cross-domain edge, check its structure, relevant endpoints and transaction preconditions, then the source's write rules and the target's inbound rules. A target may allow external citations and objections but restrict effective endorsements and supersession. A deployment needs a trustworthy caller or issuer identity. A namespace prefix and a self-reported actor are insufficient credentials.
- Importing an existing remote event requires transport authorization and checks of its format, digest, predecessors and integrity. Private local rules for new writes must allow exchange of authorized, structurally valid history. Represent locally unaccepted claims as `unverified` or `policy_mismatch` in a derived view. Recompute local annotations without changing event hashes. Reimport, reindexing and subsequent forwarding must preserve the authority boundary.

## Separate stores and read-only references

Use separate stores, credentials and backups where custodians require isolation, including for privileged legal material, nonpublic financial information, unreleased security issues, personal information and medical records. Keep restricted content out of public and general team stores. Full-history exports can include drafts and old text even if a current view hides them. Legal privilege and regulatory compliance also depend on operational practices.

A read-only cross-store reference can identify a particular node revision or an event.

```text
trail://<store-id-or-locator>/node/<node-id>@<edition-hash>
trail://<store-id-or-locator>/event/<event-hash>
```

If a locator moves, the resolver must still verify stable store identity and content hash. Possessing a reference does not grant access. A private store may receive an approved public snapshot or mirror, pin the public original, and maintain reverse indexes and change propagation on the private side. An offline peer, denied access or stale mirror requires reporting the observed cut and the unknown range. The public side must not depend on confidential plaintext. When an organization may disclose that a check was performed, publish only an authorized, scoped commitment or signed attestation. A signature establishes who signed a statement. Even a digest of guessable content can disclose the content or its existence.

Specify which observers a confidentiality claim covers. Private references must leave public events, refs, indexes, notifications and public outputs unchanged. Direct retrieval can expose time, request source or target to a public service, proxy or log. A deployment that promises to conceal even the private store's existence must distribute public data independently of private references and include traffic and logs in its observations.

When sensitive text may need to be destroyed, keep it from the outset in deletable controlled storage or encrypt it under a separately destructible key. The core retains only permitted anchors, commitments and causal records. Check caches, indexes, key copies and restored backups for the scope of a destruction claim. The remaining history must still be verifiable, and the controlled copies must no longer yield the sample plaintext. Copies outside the operator's control and residual identifying metadata need separate assessment.

## Seven cross-application conformance cases

These cases apply when a second independent application needs to exchange work across stores. At that stage, use controlled stores and representative synthetic inputs with the two applications. For each case, retain the input, authority and visibility configuration, observed replies and one incorrect behavior the case can distinguish. X1 through X5 retain their original identifiers. X6 and X7 cover shared targets and reversible alignment. A full claim requires all seven on the named protocol and deployment.

| Case | Required observations |
|---|---|
| X1. Heterogeneous exchange | Give A and B independent origins, same-named local objects, custom data and refs. Exchange in both directions, reorder and resend. Compare events, origins, unknown attributes and pins. Distinguish same-named refs by authority. Change the grouping with a third store to check associativity. Preserve opposing hierarchy intentions and prevent an effective cycle in either arrival order. |
| X6. Shared targets | A human and an agent follow separate paths and reach opposite conclusions about the same publication. One reverse lookup returns both paths and their visible origins. A similar but distinct target stays separate. Exact-version lookup preserves the distinction between pins of a shared logical target. With many unrelated events, paging must return every visible match. Several accounts of one test must still expose their common upstream source. Reordering, duplicate delivery and rebuilding the index must reproduce the result. |
| X7. Reversible alignment | Start with two separate paths with historical citations. An identified supersession claim brings their current navigation together. Challenge the exact edge and accept the refutation under the specified authority. Compare original IDs, revisions, contents and direct citations before and after separation. Cover an unaccepted objection, a wrong edge ID, another valid connection, repeated delivery and reconstruction. |
| X2. Propagating changes in evidence | A depends on revision v1 of B, and C is independent. Supply a new revision, a withdrawal and an attributed objection in turn. Check the affected set, paths and reasons. Old citations still open v1, and a verification of v1 does not endorse v2. Distinguish forks and rejected candidates. Exclude C. A dead end that relied on a changed external premise becomes eligible for reassessment. |
| X3. Scoped hooks and inbound protection | A's strict rules leave B's internal writes unaffected. B can cite or challenge A. An unauthorized endorsement or supersession is rejected atomically, including when B claims A's name. Readers can distinguish an advisory warning from an enforced rejection. |
| X4. Local acceptance during sync | Two stores retain the same authorized, structurally valid events from a remote packet. One endorses a claim. The other exposes its local reason for withholding endorsement and excludes the claim from its verification view. Reimport and rebuilding preserve the result. A changed policy can recompute local status. A bad hash or missing parent causes rejection of the whole packet. |
| X5. Read-only references and disclosure | Fix all public inputs and vary whether a private reference exists and what it contains. Compare the public export, refs, indexes, notifications and specified logs. Look for private IDs, titles and hashes. On receipt of a public correction, the private side can identify its old pin. While offline, it reports the unknown range. Add traffic observers or backup restoration only for deployments claiming traffic privacy or destruction. |

M2 delivers the first Git workflow using the three pinned review relations and the split Git anchor. Cross-store acceptance work starts when a second independent application needs it. At that point, address exchange, impact queries, shared targets and reversible alignment (X1, X2, X6, X7), then authority and reconstruction (X3, X4). X5 requires two configured trust domains and an actual data flow. Report each behavior at its demonstrated scope. Consuming applications own their domain mappings.
