# M3.5 - Scalability and operational validation

**Provisional.** The [roadmap](../ROADMAP.md#m35---scalability-and-operational-validation) asks whether a growing local history can serve a real workload within its memory, disk, response time and recovery budgets. Keep the small SQLite core and the [M3 contract for selected local cuts](m3-history-reads.md#history-coverage). This proposal adds no new guarantees, timing gates or release criteria.

## One workload for capacity, contention and citations

Combine A–C in one workload using synthetic records in disposable stores. Reuse the [shared evidence generator](workload.md#many-agents-sharing-evidence) and [page and recovery comparison](catch-up-cost.md#repeat-the-comparison). The concurrent writers in [the current exercise](../tools/measure_agents.py) deliver **the same packet**. Keep that as a retry control. Add sustained writes of **distinct updates** and count new revisions separately from retries.

| Candidate | Added complexity | Proposed treatment |
|---|---|---|
| A. Capacity | Low | Increase retained events and bytes in stages. Hold the update size and number of matching citations fixed. |
| B. Frequent reads and writes | Low to medium | Vary concurrent processes separately from simulated agents. Mix writes, exact reads, cut captures and incoming lookups. |
| C. Heavily cited revisions | Low | At a fixed event count, vary how many plans cite one revision. Correct it and query both editions. |
| D. Long-term retention and archives | High | Measure growth and recovery cost only. |
| E. Batch reads and indexes | Medium | Revisit [single-pin reads](catch-up-cost.md#should-exact-reads-be-batched) or an index only if a measured bottleneck warrants it. |
| F. Consistency with application state | Very high | Let the application persist pending events and reconcile delivery. |

## What to measure first

Start with two costs visible at `29380a0`. The [existing local observations](catch-up-cost.md#how-much-work-does-a-bounded-response-require) provide a baseline.

1. **Writer contention during capture.** [Capture](../crates/trail-store/src/cuts.rs) scans event IDs in an immediate SQLite transaction so it can discover additions from older schema-1 writers. Time the first capture, a repeat with no additions and a capture after a small update separately from subsequent page reads. Under load, compare writer latency, completed updates per second and busy errors with and without captures.
2. **Memory during recovery.** [Integrity verification](../crates/trail-store/src/integrity.rs) collects decoded events in memory, admits them into a separate in-memory database and replays ref receipts. Record peak memory and elapsed time separately for verification, verified backup, restore and index rebuild. Track database and journal bytes as history grows. Distinguish individual process peaks from total memory under load.

## When to change the core

Record the build, machine, input and response sizes, concurrency, repetitions, read latencies, failures and resource limits. Preserve failed attempts including `store_busy` when extending [the measurement helper](../tools/measure_workload.py), which currently stops on a nonzero exit. Reserve disk and memory for recovery. Report the largest successful run and why testing stopped. A run that fits one machine establishes no general deployment limit.

**Check each sampled cut.** Start from a common baseline. Assign separate objects to writers and verify that their new revision IDs are disjoint before timing. Record write and capture intervals on one monotonic clock. Read every [`all` page](event-pages.md#request-and-response) at the saved cut and compare the IDs and bodies with the baseline and generated packets. Include every successful update acknowledged before capture began. Exclude packets first sent after capture returned. Each overlapping packet must appear in full or be absent.

After a later write, read the original cut again and require identical results. Compare old pins, incoming citations and catch-up with a full replay of the same cut. A live `event export` can include later writes.

**Check recovery separately.** Event packets omit cuts, refs and receipts. Pause writers and back up a store with a saved cut and at least one accepted ref update. On the [restored copy](recovery.md#take-a-snapshot-and-rehearse-recovery), compare the saved read, ref target, generation and receipt with the original observations before capturing again. Retain the [interruption and retry controls](event-pages.md#storage-and-trust).

If a repeatable result misses a downstream budget, compare the smallest local fix on identical inputs, including write and rebuild costs. Preserve existing APIs, wire formats, schema and crate boundaries. If the budget is unknown or the benefit does not justify the upkeep, record the evidence and stop. Consider a new shared concept only when actual applications demonstrate a common gap.

## Boundaries

**History.** Keep [retention](admission-order.md#retention-questions) separate from deletion. Any future pruning or tiered archive proposal must explain how old pins resolve, how ancestry is verified, which saved cuts survive, how archived events return and how a backup restores the promised history.

**Application state.** A game can save a learned skill and the exact pending event, including its stable object key, in one application transaction. After a crash or lost reply, [retry the same authorized event or packet](recovery.md#retry-a-write-after-losing-the-reply) and reconcile the result before marking delivery complete. Duplicate intake preserves the event set. It cannot make two stores commit together or guarantee exactly-once external effects.

Keep game rules, physics, agent beliefs, access decisions, knowledge propagation and causal inference [in applications](cross-application.md#what-stays-with-the-application). The [M4 decision](../ROADMAP.md#when-to-expand) depends on a separate need for arbitration across machines.

## Why keep the scope small?

| Repository snapshot | Product lines | Tests, tools and CI lines |
|---|---:|---:|
| Late M2 · `0d819d1` | 3,220 | 2,609 |
| After #25 · `99eae3b` | 3,514 | 4,329 |
| M3 complete · `2107f97` | 4,018 | 5,809 |
| After #32 · `29380a0` | 4,018 | 6,617 |

From #25 to #32, product lines grew **14.3%** and tests, tools and CI grew **52.9%**. This measures the amount of code to maintain. It cannot quantify engineering hours or test quality.

Count physical lines in each Git tree, including comments and blanks. Split Rust sources at trailing `#[cfg(test)]` modules and count those modules and Rust test files with `tests/*.py`. Add `tools/*.py` and `.github/workflows/*.yml` to the support total. Exclude documentation, fixtures, proofs and policy files.

At `29380a0`, the 23 product files split into `trail-model` (5 files, 639 lines), `trail-store` (12, 2,035) and the CLI (6, 1,344). The longest product file spans 353 lines after excluding tests. Tests account for 4,619 lines, 12 tools for 1,571 and two workflows for 427.

The three crates have four distinct direct external dependencies in total. The sole storage backend is SQLite through `rusqlite` in `trail-store`. There is no resident service or distributed runtime.

### Planning estimates

These subjective scores out of ten capture design risk and maintenance judgment at `29380a0`. They carry no acceptance thresholds.

| Perspective | Estimate |
|---|---|
| Current design | Code size 3, architecture 4, conceptual complexity 6, correctness demands 8, long-term maintenance 6 |
| Existing features | Immutable events and exact pins 3 each, forks and merges 5, SQLite persistence 5, CAS and receipts 6, fixed cuts 6, backup and restore 7, incremental recovery 7 |
| Possible directions | M3 overall 5–6, measurement and targeted fixes 6, tiered archives 7–8, general permissions, knowledge propagation and causal inference together 8–9, distributed coordination with cross-system transactions 9–10 |
