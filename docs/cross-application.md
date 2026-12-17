# Cross-application exchange and path convergence

An exploration can succeed, fail, stall, be challenged, or become worth revisiting. Each path should remain readable at the revision and within the visibility scope in which it was recorded. A research tool can cite a test result and a release tool can use the same result as evidence. If the result changes, both tools can find the decisions that used it. Applications share revision identity, edge direction and observable results. Each application and its authority choose their own scoring, approval and notification rules.

**Scope.** This document describes a proposed interoperable deployment. The [M1 contract](m1-contract.md) and [implementation roadmap](../ROADMAP.md) describe the current scope. The [M3 examples](m3-history-reads.md#what-can-a-new-reader-recover) exercise parts of this design with ordinary events and synthetic inputs. Select further work by the behavior a consumer needs. A second application can start with a single exchange.

## When to use each case

The case numbers identify independent questions. Follow prerequisites in the actual workflow. For example, accepting contributions from an outside reviewer can require authority checks even with one application. Reversing a previously accepted alignment requires knowing who could accept or withdraw it and which view was visible at the time.

| Case | What to check first | What needs a downstream example |
|---|---|---|
| X1. Heterogeneous exchange | Round-trip permitted unfamiliar data, exact pins and forks across stores. Keep each authority's refs separate. | When clients share a hierarchy, decide which edges take effect together, who resolves cycles and whether multiple parents are valid. |
| X2. Changes in evidence | Find direct citations of an old revision. Show that reviews remain on the version reviewed. | When a correction must reach indirect dependents, distinguish a necessary premise from background evidence and describe how adoption changes the affected set. |
| X3. Write authority | Before accepting outside writes, distinguish an independent review from permission to revise an existing object or endorse it on someone's behalf. | When applications enforce different inbound rules, specify credentials, hook scope, failure behavior and advisory versus mandatory checks. |
| X4. Local acceptance | Preserve each receiver's chosen revision when exchanging events. | When two receivers legitimately disagree, replay each adoption decision under its own policy and visibility rules. |
| X5. Disclosure | Separate stores and backups before handling restricted material. Identify the outputs a private reference must leave unchanged. | Use two trust domains and a real transfer path to scope disclosure, deletion and traffic privacy claims. |
| X6. Shared targets | Use the Git target and pin to distinguish the same path from the same bytes. Preserve unfamiliar schemes. | When another scheme is needed, supply examples of equivalent and distinct targets, versions and fragments. Measure paging against actual lookup patterns. |
| X7. Reversible alignment | Preserve independent identities and exact historical citations. Use ordinary revision ancestry for changes within one object. | When distinct objects must be aligned and later separated, define equivalence, succession, withdrawal authority and the observations needed to replay both views. |

Report partial results at the scope tested. The [full conformance cases](#seven-cross-application-conformance-cases) below retain the stronger requirements for a deployment claiming complete interoperability.

## Candidate cases for M3

X8–X15 are design exercises for [M3](m3-history-reads.md). The [reference histories](../tests/history_reads.py), [reconstruction checks](../tests/reconstruction.py) and [workload measurements](workload.md#many-agents-sharing-evidence) cover selected examples. They leave the X1–X7 interoperability criteria unchanged. Start with ordinary records, exact citations and isolated replays. Keep the application rules and expected answers with the test inputs. Identify any behavior that needs a new core guarantee.

### X8. Independent agent observations

A departure notice changes from east (N1) to west (N2). All three agents originally cited N1. A later forecast F reaches all three. At the same final cut, compare the authorized observer's records with the inputs actually delivered to each agent.

| Agent | Recorded delivery | Current plan |
|---|---|---|
| A | N1, N2, F | Cite N2 and F. The earlier plan still cites N1. |
| B | N1 and F only | Keep N1 and F. The newer forecast must remain available even though the notice is old. |
| C | N1, N2, F | Record a reason for questioning N2 and keep the plan based on N1 and F. |

Check both the plan and the delivery record. B and C agree on the destination for different reasons. Make delivery explicit in the fixture. Without a complete delivery record, report receipt as unknown. A self-reported actor name grants no access. The application controls delivery, visibility and belief. Use [X5](#seven-cross-application-conformance-cases) separately for disclosure claims.

### X9. Intermediate history

Run [the same revisions in different commits](admission-order.md#same-revisions-different-commits). Compare the final view and the view after the first import. A reader claiming ordered replay must distinguish a visible closure from a closure and reopening committed together. Remove the intermediate evidence in a control run and require an explicit gap. For an adoption history, also exercise a ref update with no new event.

### X10. Multiple time domains

Start with an open route. In one simulated calendar a closure takes effect Tuesday, a witness observes it Wednesday and an author records the report Thursday. The local store admits it in batch 7. A correction in batch 8 moves the effective date to Thursday. The application applies the latest admitted report at each cut.

Ask whether the route was open on Wednesday. The answers at cuts 6, 7 and 8 must be open, closed and open. Repeat the query at cut 7 after the correction. It must still say closed. Run another calendar with the same day labels and different facts. Keep the results separate. Applications define calendar identity, occurrence, observation, authorship, correction and effective dates. Local commit order determines when each report became available here.

### X11. Many readers and writers

Use the [shared evidence workload](workload.md#many-agents-sharing-evidence). Verify original pins, current citing revisions and unrelated records before and after a sparse update, retry and rebuild. Then vary the number of concurrent readers and writers independently. Record failures and latency alongside the before and after views. Actor count alone says nothing about concurrency.

### X12. Reconstruct derived knowledge

From each current plan in X8, collect the source editions it cites. A separate rule lists agents whose plan still cites N1. The expected result is B and C. A delivery query for N2 returns A and C. Discard only the derived indexes in a disposable copy, rebuild under the same rule version and access scope, and compare both lists and their exact pins with the expected results. Rebuild again after redelivery.

The store rebuild covers [core lookups](recovery.md#diagnose-a-failed-check). The application rebuilds its own views. Retain decisions, observations and any generated text cited as evidence. Withhold a required input in a separate control and report the resulting gap.

### X13. Causal provenance

Why did A's plan in [X8](#x8-independent-agent-observations) switch to west? Extend the example with a routing rule. If the east departure is closed, choose west. Otherwise follow the supplied notice. In the recorded run, east was open and the planner supplied N2. The rule chose west. A's plan also cites forecast F, which the routing rule never read.

Have the application record the operation, prior state, exact rule revision, inputs consumed and output as it runs. Use ordinary `cites` edges to find the pinned records. Check the execution record against the fixture. N2 must appear among the inputs and F must appear only as context for the plan. Withhold the execution record and keep the plan and deliveries. The reader can still report the plan's citations but must leave actual input use unknown.

### X14. Competing causal hypotheses

Two reviewers explain the same westbound plan. One attributes the change to N2. The other cites a report that the east departure was closed. Store each explanation as its own versioned object, for example `example/hypothesis`. Each cites the plan and its proposed cause. The application can label those roles with exact coordinates in an event annotation such as `example/roles`. Check that each coordinate matches a citation.

Attach a `verifies` review and a `contradicts` review to the first hypothesis. Revise it to limit the claim to the recorded rule with east open. Repeat the citations in the new snapshot. After exchange and index rebuild, query incoming citations on the plan. Open the citing revisions and filter by hypothesis kind and head status. Expect two current explanations and one earlier revision. Both reviews must still target that earlier revision. Their count cannot settle the disagreement.

### X15. Counterfactual reconstruction

Would A's route have changed if the planner had supplied N1 instead? Have the application run two simulations from the same state immediately before the choice. Keep the rule revision, environment and other inputs fixed. Change only the supplied notice. Repeat the pair with east closed as a control.

| Starting state | N2 supplied (west) | N1 supplied (east) | Does the choice change? |
|---|---|---|---|
| East open | West | East | Yes |
| East closed | West | West | No |

Give each simulated run its own object. Pin its baseline, rule and input, label the intervention and save its output. Replay the records in isolation and check all four results against the table. The original plan and execution record must remain unchanged. The comparison describes this rule under these conditions. It cannot establish how a traveler actually behaved. For a stochastic model, record the randomness and repeat the comparison across trials before estimating an effect.

These cases use the [current event format](m1-contract.md#event-bodies-coordinates-and-edges). Revision ancestry describes edits to one object. A citation identifies a source. Neither establishes causation. The application interprets roles, evaluates explanations and runs simulations. The core preserves the records and exact links. No `causes` verb or inference engine is required.

## What stays with the application

The [M3 exercise](m3-history-reads.md#two-readers-one-correction) asks readers to agree on which revisions and links they can see. Two applications may use those facts differently. Start with a small exchange of permitted records and compare what each reader recovers. Introduce a shared operation when the same observable behavior is needed and the existing model falls short.

| Case | Start with | Evidence that would justify more |
|---|---|---|
| X1, X2, X7. Relationships | A symmetric link between two questions can have its own identity, reasons and archive history. A question's interpretation of evidence can instead be keyed by the question and source. Model a separately reviewable inference as an ordinary versioned object citing both inputs. Point an objection at that inference revision. | Show a query that object revisions and exact edges cannot support. Before adding verbs or traversal, compare direction, duplicates, withdrawal and whether a second hop has any meaning. A related question need not be a prerequisite. |
| X2. Affected records | When E2 corrects E1, look up incoming citations of E1. Keep each interpretation and its original pin. The application chooses which claims to review. | Measure many reverse lookups at one cut before adding a batch operation. Demonstrate when indirect dependents need action even if the intermediate conclusion still holds. |
| X3, X4. Conditional writes | An archive operation can guard the edited questions alone. Publishing a decision may also require that specified evidence remains adopted. Moving a reader's focus need not invalidate either operation. | Test a changed target, an unrelated edit and a new objection that touches no existing ref. A single ref CAS protects only its generation. Checking several known refs can still miss a new objection. Define which writers and imports must participate before promising absence of new objections. |
| X5. Selective publication | Preview a separate record containing only material approved for publication. Test private text in an old revision, omitted links, free text and backups. Removing a structured link can still leave its contents in prose. | Decide whether counts and hashes of guessable inputs may be disclosed. Verify the policy across real trust domains. A later redaction leaves old revisions in a full export. Sending only a child to an empty store fails the parent check. |
| X6. Sources and retention | Compare a Git passage with a message or document fragment. State the source identity, version, position units and retained bytes. A stored excerpt can remain readable after an original disappears. | Show which sources should match across editions before indexing a new scheme. Require matching access, retention, deletion and offline recovery needs before sharing a content store. |

Keep session focus, tree layout, ranking and decisions about sufficiency in each application. An atomic edit to several records alone does not require a transaction over several publication refs. First test whether one ref pointing to an immutable selection can express the decision.

## What must survive composition

| Layer | Shared behavior | What readers compare |
|---|---|---|
| Immutable events | Stores authorized to exchange data preserve verifiable events, origin, unfamiliar domain data and existing citations. | Canonical event sets, original contents, pins and conflicts. Identical canonical content under the same revision ID can be deduplicated. Different content under the same revision ID requires rejection with the receiving state intact. |
| Path convergence | Independent applications can discover work through a shared external target or connect paths through an attributed, reversible alignment claim. | Each matching path, its revision and its visible provenance. Readers can reconstruct the view before and after an alignment. |
| Cross-application queries | Shared edge directions let a reader find dependents, challenges, endorsements and proposed successors, subject to revision and access scope. | At the same history cut, visibility, trust settings and policy version, compare the effective graph, changed premises and reasons to revisit decisions. These results support graph views, hierarchy traversal and review queues. |
| Policy and confidentiality | Each application declares the writes it controls. Only data permitted to coexist may enter the same physical store. Trust domains reference information approved for disclosure through read-only anchors. | Inspect immutable events, locally accepted claims and permitted disclosures separately. Endorsement, supersession and local write access require their own authority. |

**Identity.** An object's permanent key is the pair `(origin_store_id, object_ulid)`. Every store keeps that key when forwarding the object. Local names such as `notes` belong in annotations or local refs. An alias lookup may return several objects. An edge endpoint uses a permanent object key and, for a pinned relation, an exact revision ID. If distinct creations claim the same permanent key, report an origin conflict. Revision IDs use SHA-256 over the UTF-8 bytes of the RFC 8785 canonical JSON event body. The M1 wire profile restricts decoded member names to nonempty visible ASCII (U+0021 through U+007E) and number tokens to canonical safe integers. [M1 protocol contract](m1-contract.md) Importers compare the content before deduplicating identical revision IDs. The contract defines collision handling even for identifiers with negligible collision probability.

**Exchange between unrelated stores.** Specify stable store identity, object origin, a supported outer packet format and the authority for each ref. Namespaces distinguish domain terms. Preserve unfamiliar domain data allowed by the format. Draft 2 supports unfamiliar kinds and valid annotations while keeping event members and edge verbs closed. An unsupported outer protocol gets an explicit result. Two same-named refs from distinct authorities remain distinguishable unless an explicit decision reconciles them. Importing their events cannot create a single globally exclusive claim.

## Reserved relations

Draft 2 accepts three revision-pinned verbs, `cites`, `verifies` and `contradicts`. The event's `kind` identifies the domain type and its `parents` name preceding revisions of the same object. The proposed `parent` relation describes a hierarchy across objects.

The table describes the full design. Reserve `parent`, `depends_on` and `supersedes` for evaluation with downstream examples. Their semantics and encoding remain open. A deployment claiming full support for this design must demonstrate the observable behavior of all six relations. Readers may traverse an edge in reverse while preserving the recorded direction.

| Verb | Direction | Revision or structure | Reader behavior |
|---|---|---|---|
| `cites` | Citing record to source | Pin the exact source revision. | Open the source as cited. When a new version is adopted, list citations that still use an earlier one. |
| `verifies` | Evidence, test or approval to subject | Pin the exact revision verified and preserve the issuer and verification record. | List endorsements accepted locally for that revision. A new revision needs its own endorsement. |
| `contradicts` | Counterevidence or objection to challenged subject | Pin the exact challenged revision and retain who raised the objection. | Show the challenge and any affected paths. A dead end based on an external premise can become eligible for reassessment when that premise changes. Reopening the path as viable requires new evidence. |
| `parent` | Child to parent | The effective hierarchy must be acyclic. Forest configurations also permit at most one parent per child. | Expand subtrees and aggregate upwards. Applications decide whether archiving one object also archives its descendants. |
| `depends_on` | Downstream conclusion or work to upstream premise | Effective dependencies must be acyclic. The edge may carry a revision pin (`pin_edition`). Floating edges must distinguish the adopted version from concurrent candidates. | Starting at a corrected, withdrawn or challenged premise, return direct and indirect dependents, their paths, reasons and revisions. |
| `supersedes` | New object or merged result to predecessor | The effective supersession relation must be acyclic. | Navigate from an earlier object to its successors. Return the candidates or an explicit decision at a fork. Direct reads and existing pins still lead to the original. |

A `stale` reason identifies a specific change to the version previously used. An `impacted` result identifies a dependency path that warrants examination. Distinguish a revision, withdrawal, fork and objection. An unapplied draft or an objection that the local authority has yet to accept has a different effect from an adopted change. Conclusions reached by traversal remain subject to the reader's judgment.

The extended cross-application wire format may carry custom edges and edge annotations. M1 Draft 2 accepts only the three standard verbs and the closed edge shape in its schema. In the extended format, use `<namespace>/<verb>` for custom edges, such as `sre/escalated_to` and `game/unlocks`. Readers can preserve, exchange and display unfamiliar edges as neutral connections. Only recognized semantics participate in standard impact or cycle checks. Use a standard verb for a standard meaning and qualify it with annotations as needed, such as `legal/dependency_strength="binding"` on `depends_on`. A private synonym for a standard dependency would break cross-application discovery. An application can declare a mapping and provide examples to establish semantic equivalence. Name syntax alone cannot establish it.

**Offline cycle.** Two independent stores can each accept one locally valid edge, A to B and B to A. Making both effective creates a cycle. Preserve both verifiable intentions on import. A query of the effective graph must expose the conflict or return the designated authority's resolution, consistently across arrival orders. When an endpoint is invisible, the cycle check is inconclusive. Recording an intention and admitting an effective edge require distinguishable outcomes.

## Three ways to connect paths

An engineer and an agent may trace the same Git commit and report opposite results. A shared view should find both paths, including versions, origins, environments and outcomes. Seeing different environments may explain the discrepancy. Independence and reliability also depend on the inputs each participant used.

### Discover shared external targets

The reserved `core/anchors` annotation holds records with a logical `target` and a pinned `at` snapshot. For Git, `target` is a structured object containing `scheme`, `repo` (a declared repository UUID) and `path` (an exact repository-relative UTF-8 path). The `at` record contains the Git object hash algorithm, commit ID and blob ID, with an optional line range in that blob. A line range constrains the original citation. Index the logical target so a lookup for the path finds decisions across different commits.

For `trail brief`, resolve the same target in the adopted comparison snapshot, which may be a specified HEAD. Compare blob IDs within their object format. An unrelated commit that retains the blob leaves the cited file unchanged. A different blob flags a changed file for review, including when the change lies outside the pinned lines. Missing paths, unsupported entry types and unavailable Git objects have distinct results. Compare the chosen commit tree independently of the index and working tree. A rename needs an explicit path correspondence to connect the old target to the new one. Direct historical reads still use the recorded commit and pin.

The store's public reverse lookup returns matching objects, revisions, path entry points and visible origins. Objects with the same anchor keep their individual identities. At a fixed cut, the M1 brief uses each visible object head and the exact source revisions cited by current heads. Removing an anchor in a sole successor removes the direct match. A current decision still citing the earlier source keeps its pinned evidence. Forked heads remain distinguishable, and historical reads retain older matches. The index can be rebuilt from authoritative events.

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

- The event body carries the required top-level `kind` field for the domain type (`<namespace>/<type>`). Use `<namespace>/<key>` for annotations and `refs/<namespace>/<subkey>` for named refs. The protocol reserves `core/*`, including `core/anchors`, `core/stale` and `core/policy_flag`. A client can supply a default prefix.
- Each hook declares the namespaces, object types or edge types it covers and its mode. An `enforce` hook rejects a violating local submission atomically. An `advisory` hook permits it and records an attributed, retrievable warning. Specify what happens when matching information is missing, execution fails or a deadline expires. Applications own their domain rules and eligibility lists.
- For a cross-domain edge, check its structure, relevant endpoints and transaction preconditions, then the source's write rules and the target's inbound rules. A target may allow external citations and objections but restrict effective endorsements and supersession. A deployment needs a trustworthy caller or issuer identity. A namespace prefix and a self-reported actor are insufficient credentials.
- Importing an existing remote event requires transport authorization and checks of its format, digest, predecessors and integrity. Private local rules for new writes must allow exchange of authorized, structurally valid history. Represent locally unaccepted claims as `unverified` or `policy_mismatch` in a derived view. Recompute local annotations without changing event hashes. Reimport, reindexing and subsequent forwarding must preserve the authority boundary.

## Separate stores and read-only references

Use separate stores, credentials and backups where custodians require isolation, including for privileged legal material, nonpublic financial information, unreleased security issues, personal information and medical records. Keep restricted content out of public and general team stores. Full-history exports can include drafts and old text even if a current view hides them. Legal privilege and regulatory compliance also depend on operational practices.

A pinned object reference carries the logical coordinate `(origin_store_id, object_ulid, revision_id)`. An event-only reference can carry its content-addressed revision ID. Supply an optional retrieval locator as a transport hint outside the hashed assertion. Readers compare and index the logical coordinate independently of the hint.

For example, store A creates an object and store B mirrors it. A reader may fetch revision R from B and later from another mirror. Both deliveries must verify against R's content digest and, for an object reference, the originating store and object ID in the returned event. Changing the locator leaves the citation and its identity intact. Choosing a discovery or transport mechanism remains part of later cross-store work.

Possessing a reference does not grant access. A private store may receive an approved public snapshot or mirror, pin the public original, and maintain reverse indexes and change propagation on the private side. An offline peer, denied access or stale mirror requires reporting the observed cut and the unknown range. The public side must not depend on confidential plaintext. When an organization may disclose that a check was performed, publish only an authorized, scoped commitment or signed attestation. A signature establishes who signed a statement. Even a digest of guessable content can disclose the content or its existence.

Specify which observers a confidentiality claim covers. Private references must leave public events, refs, indexes, notifications and public outputs unchanged. Direct retrieval can expose time, request source or target to a public service, proxy or log. A deployment that promises to conceal even the private store's existence must distribute public data independently of private references and include traffic and logs in its observations.

When sensitive text may need to be destroyed, keep it from the outset in deletable controlled storage or encrypt it under a separately destructible key. The core retains only permitted anchors, commitments and causal records. Check caches, indexes, key copies and restored backups for the scope of a destruction claim. The remaining history must still be verifiable, and the controlled copies must no longer yield the sample plaintext. Copies outside the operator's control and residual identifying metadata need separate assessment.

## Seven cross-application conformance cases

To claim full interoperability, exercise all seven cases on the named protocol and deployment with two independent applications, controlled stores and representative inputs. For each case, retain the input, authority and visibility configuration, observed replies and one incorrect behavior the case can distinguish. Consuming applications own their domain mappings.

| Case | Required observations |
|---|---|
| X1. Heterogeneous exchange | Give A and B independent origins, same-named local objects, custom data and refs. Exchange in both directions, reorder and resend. Compare events, origins, unknown attributes and pins. Distinguish same-named refs by authority. Change the grouping with a third store to check associativity. Preserve opposing hierarchy intentions and prevent an effective cycle in either arrival order. |
| X2. Propagating changes in evidence | A depends on revision v1 of B, and C is independent. Supply a new revision, a withdrawal and an attributed objection in turn. Check the affected set, paths and reasons. Old citations still open v1, and a verification of v1 does not endorse v2. Distinguish forks and rejected candidates. Exclude C. A dead end that relied on a changed external premise becomes eligible for reassessment. |
| X3. Scoped hooks and inbound protection | A's strict rules leave B's internal writes unaffected. B can cite or challenge A. An unauthorized endorsement or supersession is rejected atomically, including when B claims A's name. Readers can distinguish an advisory warning from an enforced rejection. |
| X4. Local acceptance during sync | Two stores retain the same authorized, structurally valid events from a remote packet. One endorses a claim. The other exposes its local reason for withholding endorsement and excludes the claim from its verification view. Reimport and rebuilding preserve the result. A changed policy can recompute local status. A bad hash or missing parent causes rejection of the whole packet. |
| X5. Read-only references and disclosure | Fix all public inputs and vary whether a private reference exists and what it contains. Compare the public export, refs, indexes, notifications and specified logs. Look for private IDs, titles and hashes. On receipt of a public correction, the private side can identify its old pin. While offline, it reports the unknown range. Add traffic observers or backup restoration only for deployments claiming traffic privacy or destruction. |
| X6. Shared targets | A human and an agent follow separate paths and reach opposite conclusions about the same publication. One reverse lookup returns both paths and their visible origins. A similar but distinct target stays separate. Exact-version lookup preserves the distinction between pins of a shared logical target. With many unrelated events, paging must return every visible match. Several accounts of one test must still expose their common upstream source. Reordering, duplicate delivery and rebuilding the index must reproduce the result. |
| X7. Reversible alignment | Start with two separate paths with historical citations. An identified supersession claim brings their current navigation together. Challenge the exact edge and accept the refutation under the specified authority. Compare original IDs, revisions, contents and direct citations before and after separation. Cover an unaccepted objection, a wrong edge ID, another valid connection, repeated delivery and reconstruction. |
