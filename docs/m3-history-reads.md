# M3 plan for stable reads and incremental updates

The [roadmap](../ROADMAP.md#m3---read-a-stable-history-and-catch-up) prioritizes a reader that can finish an earlier view, then catch up to a later one. The [fixed read and catch-up example](event-pages.md) runs across separate requests. The complete packet references below provide independent checks.

## History coverage

M3 starts with the entire event set of one authorized local store at **selected committed cuts**. Coverage begins at the reader's first retained baseline. A cut contains all or none of each atomic import. Preserve superseded revisions and exact links, including unresolved targets. Between two retained cuts recover the additions needed to reproduce the later event set. There is no guarantee that a reader can observe every intervening commit. If the baseline is unavailable or belongs to a different history, start over and report the missing interval as unknown.

This guarantee needs no global clock, continuous operation log, application data migration or change to event identity. It excludes ref and receipt history, effective dates, agent delivery, beliefs and access decisions. Retain those inputs separately when needed. A consumer requiring ordered replay must first specify which intermediate states matter and how long they remain available.

## Two readers, one correction

An investigation tracks two questions. Did a trial work at all? Is it reliable enough to repeat? Both answers cite the same observation, E1, which reports eight successes in ten trials. An agent interpreting the first question sees evidence of feasibility. A reviewer considering the second wants a larger sample.

An independent investigation tool already supports reading a fixed project version in pages, fetching selected rows at that version and following later changes. In a local exercise with a 2,048-byte graph page budget, the first page returned 18 of 24 questions. Another writer added a question. The second page returned the original six remaining questions. A separate change query found the new one. This observation motivates the workflow. The tool uses its own storage and its page sizes set no target for trail-core.

For a self-contained test, start with three records. Store E1 and two question records, each containing its answer and a `cites` edge to E1. Have one reader page through questions and another maintain an index of direct citations. Choose a budget that fits one question per page.

| Step | Investigation reader | Citation index |
|---|---|---|
| Capture the starting view A | Start a bounded read and stop after the first page. Save the full result from an isolated copy for comparison. | Record both answers citing E1 and save the position through A. |
| While the reader pauses, commit a batch | The writer adds a third question with no citation and corrects E1 to E2, now reporting seven successes. Both changes belong to one commit. | A reader can observe either side of that commit. It must never publish a view with only half the batch applied. |
| Finish A after the write | Resume and open the original evidence. Across all pages, see the original two questions once each, E1 as the source head and no E2. | The saved A index still resolves both citations to E1. |
| Catch up to the new view B | Find the added question and E2. Open E1 by its exact coordinate and still read eight successes. | E2 is now the source head. E1 still has two direct citations and E2 has none. |
| Interrupt, retry and rebuild | Repeat the last delivery after losing its acknowledgement. Compare with a full read at B. | Rebuild from the retained inputs at B. Compare heads, exact links and unresolved targets with the incrementally updated index. |

Repeat with a decision and a late review using the [recorded handoff](conformance.md#full-exports-as-a-reference-for-paging). The review sorts before the previous maximum digest. A larger digest cannot serve as a test for a later arrival. An application decides whether to reopen the investigation or reconsider a decision. Only recorded links support this lookup. A reference buried in prose can escape it.

Run `python3 -B tests/history_reads.py --bin target/debug/trail` after a locked build. Import [the initial packet](../fixtures/history-reads/initial.json) and [the correction](../fixtures/history-reads/correction.json) as separate transactions. Compare both cuts against the [pinned answers](../fixtures/history-reads/expected.json) and separate full replays. Both additions sort below the previous maximum digest. The [second exercise](admission-order.md#same-revisions-different-commits) demonstrates why a matching final export cannot prove which intermediate heads were visible.

## Read guarantees and recovery criteria

A **cut** identifies a complete state within one retained local history. An object revision identifies immutable content. The same revision can be present at one cut and absent at another. The Git comparison selected by `trail brief --at` is independent of both.

### Choose what the reader must recover

For each workload, name the view, the inputs it covers and the answer required after a disconnect.

| Reader | Acceptance at the end of an interval |
|---|---|
| Rebuild a current view | Compare with a full replay at the upper cut under the same rules and access scope. For a replica of all events, compare the complete set including superseded revisions. For a projection, compare every promised field. |
| Reconstruct intermediate history | Also compare the ordered local commits and the answer at each promised boundary. Include ref-only changes if the scope covers adoption. A partial history must identify gaps even when the final view is correct. |

The [closure and reopening case](admission-order.md#same-revisions-different-commits) distinguishes these requirements with identical final packets. Establish the first guarantee for the two-reader exercise. Test the stronger one where a consumer needs it. Neither requires a global clock across stores.

At one cut, distinguish the records present, the subset a caller may access, the exact inputs actually delivered and the conclusion an agent records. An agent can cite an old notice and a newer forecast together. Moving the whole store back to an earlier cut would lose the forecast. Use explicit observations and pins where those distinctions matter. [X8 and X10](cross-application.md#candidate-cases-for-m3) test mixed observations and late reports.

### Finish a fixed read

The [page contract](event-pages.md#request-and-response) covers these cases for the whole-store visibility scope. Run the [CLI checks](../tests/event_pages.py) across process boundaries.

- Keep the query and ordering fixed across pages. Use the same cut and visibility scope for the corresponding detail reads. Recheck access on resumption. A saved position grants no access. If the original read can no longer be served safely, stop and require a fresh read.
- Bound the number of results and the encoded bytes of a successful page, including continuation metadata. Distinguish complete, more available and a single indivisible item over budget. Let a caller retry that item without silently skipping it or looping on an empty page. Test multibyte text, an exact fit, an empty result and a final partial page.
- At the earlier cut, keep a missing citation target unresolved even after it arrives. Preserve both heads of a fork even after a merge. Compare incoming links and their head status with a full replay **at that cut**. Report an unavailable cut separately from an object absent at a valid cut.

### Catch up and resume

The [interval query](event-pages.md#catch-up-after-a-completed-read) uses the same page limits. The [reference consumer](../tests/event_changes.py) saves the upper cut after one atomic import. It stages the whole interval in memory for a private replica. It can replay an accepted interval if its checkpoint still describes the earlier state.

Start after the completed cut A and cover changes through a chosen upper cut B, including B. Apply the same count and byte limits to the change pages. Add a later write during traversal and verify that it appears only in the next interval. Retain enough information for a reader to recover changed records at the promised cut. A notification alone cannot recover missed changes.

Apply changes and persist the corresponding position together, or make replay safe before advancing. A rejected import advances no applied position. Retrying an accepted batch must have no duplicate effect. Preserve parent prerequisites for admission. If the affected set is uncertain, rebuild from a complete view.

**Interrupt the batch.** Set a budget that fits either change alone. If delivery splits the batch, stop after receiving just one change. Reopen the reader and verify that its published view and applied position are still at A. Resume or redeliver and compare the result with B. If the reader requires a whole batch per page, verify that it reports the size problem, stays at A and can retry with a sufficient budget.

Test restart, index rebuild, interrupted delivery and two restored copies that diverge under the same authority. Resume only when the saved position still identifies the required history and remaining results. On a gap, expired history or an incompatible position, discard partial results and request a new baseline. Never combine the first pages of one history with the last pages of another. Rebuilding a current view leaves any missing interval in the historical record unknown.

### Decide what must survive

Start with the [retained observations](independent-reader.md) and [local admission study](admission-order.md). Answer the [retention questions](admission-order.md#retention-questions) before collecting long-lived records. State where coverage starts and which intermediate cuts can be reconstructed. A permanent log of every local operation remains optional.

The first exercise covers events. A view that also promises historical adoption must account for ref updates and clears even when no new revision arrives. Keep local authority data out of event packets. Preserve current format tags, canonical bytes and pins. Test old data on the new reader, incompatible readers on upgraded stores and saved positions across upgrades against the [compatibility matrix](conformance.md#read-and-write-matrix).

For [X13–X15](cross-application.md#x13-causal-provenance), a recorded answer needs the outcome and its exact pins. Identifying the inputs consumed requires a trusted execution record. Reviewing an explanation requires its pinned version and the reviews of that version. Running the rule again additionally needs the rule body, starting state, inputs, environment and any random choices. During M3-E, replay the records in a fresh store and compare the exact citations and reviews. Omit the cited rule object and all its revisions from a second replay. The stored outcome should remain readable and the rule citation unresolved. The application must report that it cannot reproduce the decision.

## Delivery and measurement

1. **M3-A. Establish the reference results.** The [reference test](../tests/history_reads.py) compares committed batches and pinned answers with isolated full replays. Keep these cases as controls when storage changes.
2. **M3-B. Exercise bounded reads.** Test concurrent writes between requests and process restarts without keeping a database transaction open while an agent reasons. Measure the work needed for one page separately from its output size.
3. **M3-C. Exercise incremental recovery.** Compare the recovered result with the chosen reference after each supported interruption. Include discovery, transfer, application and checkpoint costs. Compare the [known update](workload.md#separate-history-size-matching-reviews-and-update-size) with [discovery through checkpoint replacement](catch-up-cost.md#end-to-end-costs).
4. **M3-D. Measure from the start.** Alongside M3-A, vary [reader population and shared citations](workload.md#many-agents-sharing-evidence) independently of the number of concurrent processes. Measure one correction and the work of finding readers still citing the original.
5. **M3-E. Verify each change.** Run compatibility checks and rebuild deterministic views from permitted inputs under fixed rules. Compare results with an independent calculation. Use [X8–X15](cross-application.md#candidate-cases-for-m3) selectively and report the exact cases exercised.

Record history size, match count, changes per commit, response bytes, elapsed time, peak memory and disk use. Compare normal updates, full replay and recovery against a consumer's stated budget. Consider materializing current heads only if long revision chains make that lookup a bottleneck. Include the cost of writes and index rebuilds. Measure integrity checks and verified backups separately. Bounded output alone says little about their memory use. Use deterministic correctness checks in CI and report timings with their environment.

The [single-store experiment](catch-up-cost.md#should-exact-reads-be-batched) found savings for groups of pins. Defer a public batch interface until a consumer needs those savings and can specify its behavior for missing and oversized items. For [lost replies](recovery.md#retry-a-write-after-losing-the-reply), test a read-only receipt lookup for a specific authority, caller and request. Looking up a rejected or unknown request must leave it unexecuted even if it could now succeed. An absent receipt describes only the retained history checked.

Keep the first trial independent of downstream installations, live data and dual writes. Consider an application migration only after a small exchange preserves its required behavior and demonstrates a maintenance benefit. [Application-specific decisions](cross-application.md#what-stays-with-the-application) remain outside the read contract.
