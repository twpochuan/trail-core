# Keeping trail-core's commitments across changes

**Decision.** Put the lasting M1–M3 guarantees under review now. Name selected observations in [Keelume 4.1.0](https://github.com/twpochuan/keelume/releases/tag/v4.1.0) and compare them on every full [Foundation](../.github/workflows/foundation.yml) run. Treat the comparison as advisory while we measure its reliability and cost. Keep the product, ordinary builds, readers and packages independent of Keelume.

Start with the [commitment inventory](commitment-coverage.md). For example, a change to revision lookup can affect the bytes behind an old citation, incoming reviews, visibility at a saved cut and a restored backup. A green run of the remaining tests alone would miss the removal of one of those checks.

## What to do on a change

1. **Author.** Name the affected promises before editing. Trace the write, historical read, recovery and downstream use. Include a failing example for a regression when practical. Reuse the native command. Update the contract, cases and inventory together when behavior changes.
2. **Handoff.** Give the accepted base, submitted head, tested commit and run/attempt. State which native jobs actually ran, the affected case IDs and the evidence and policy decisions separately. Explain what was removed, weakened or replaced, what the successor demonstrates, and any untested risk. A change with no affected behavior needs only that explanation. Keep private observations out of public artifacts.
3. **Independent review.** A fresh reviewer and the designated design/code reviewer each examine the whole change and downstream paths. Check both versions of the fixtures, test bodies, helper functions, call sites, feature selection, CI, architecture rules and policy. Verify at least the material failure paths. A stable name or a matching digest can hide a weaker assertion. Repeat review after revisions.
4. **Decision.** Preserve the original results. Resolve missing or disputed evidence using the native records and an explicit reviewer conclusion. For a replacement, show the old and new obligations side by side. Document any intentional loss, affected data, migration or reader fallback and the owner's decision for this comparison. Refresh the comparison and approvals if either endpoint changes. Confirm the main push independently after merge.

Git identifies the change. Native tests execute the behavior. CrateLens enforces architecture. Keelume compares tracked requirements and submitted observations. A [trail handoff](git-handoff.md) can preserve a decision and its evidence for later readers. None of these can decide that a changed contract is acceptable on the owner's behalf.

## How evidence travels

**Documentation only.** For an eligible [documentation change](../README.md#contributor-checks), Quality verifies the event base and tested commit, checks whitespace, runs the independent fixture reader and runs `keelume impact` as an advisory step. Read the step outcome in the Quality summary and the comparison in the log. A successful Quality job can still report an unavailable comparison.

Expect CrateLens, all four native jobs and the separate evidence job to be skipped. There is no native XML, map or `check` verdict. Do not reuse a previous batch or treat the skipped jobs as [release evidence](native-candidate.md#check-a-source-before-dispatch).

Review the documentation diff and its links separately. For example, deleting the [commitment inventory](commitment-coverage.md) leaves the policy files unchanged. A clean `impact` result cannot tell a reviewer that the inventory disappeared.

**Full runs.** Changes to [the M1 contract](m1-contract.md), policy, tests or any other input outside the documentation list require the full suite. The same applies if the [scope check](../tools/ci_scope.py) cannot verify the comparison.

The [project file](../.keelume/keelume.toml) uses policy schema 2. Each [invariant](../.keelume/invariants/) states one reason to preserve behavior. A verification intent names exact JUnit class and case pairs. Keep identifiers stable across internal refactors. Split a case when the two guarantees can disappear independently and someone would act differently on the loss. Avoid `all = true` for named safeguards. Never derive the required list from the reports under evaluation.

The four native platforms retain their own commands and failure status. **The Keelume comparison covers Linux x64 only.** That producer uses the default-feature debug CLI, a fresh directory outside the checkout and the same native executions. Completed cases come from the checks themselves. An incomplete native run fails. Reader-only, generator, partial group and relocated package checks do not publish a full suite.

After successful checks and cleanup the producer writes JUnit and a private digest for each closed file. [The binding helper](../tools/keelume_evidence.py) requires the fixed roster and verifies each digest before making a schema-1 map for the tested SHA. The map binds check IDs and raw hashes including multiplicity. The two initial check IDs remain intact. Other XML files are complementary inputs to `suite_linux_x64` from that same job. An unavailable report, failed bind or failed upload leaves evidence unavailable. Optional reporting cannot excuse a native failure.

The artifact `native-linux-x64-<run>-<attempt>` contains the XML files and `map.json`. Only public case identities, counts, hashes and the tested commit belong there. PR retention is seven days and main push retention is 30 days, subject to host limits. Sidecars stay on the producer. A separate read-only job follows successful Quality, CrateLens and all four native jobs. It checks the baseline, verifies the pinned Linux archive, runs `impact`, downloads that attempt's artifact with digest verification and runs `check`. Its summary and log are advisory. A skipped, cancelled or failed job supplies no approval.

## Receive a batch

Verify the repository, event, workflow revision, run, attempt, numeric job IDs and final conclusions. Inspect the checkout and compiler, native command lines and original exit codes, upload result and artifact ID. Match the ZIP digest to GitHub and each original file's SHA-256 to the producer log, including each script's digest. Withhold acceptance for conflicting diagnostics. Never pool attempts, jobs, hosts or feature sets. A partial retry can leave no complete new batch. Record the cost before requesting a new full run.

Use the **last accepted** baseline. For a PR verify the tested merge has exactly the event base and submitted head as ordered parents. For a main push compare the event's `before` with the tested push SHA and verify ancestry. If an earlier push was unreviewed, a ref was rewritten or a commit is unavailable, resolve the baseline independently. An older convenient ancestor can hide later removals. Self-comparison cannot detect any removal. A squash has its own commit and needs its own evidence.

With both commits present in a trusted local clone, put the verified v4.1.0 executable on `PATH`. Use full commit IDs in `BASE` and `TESTED` and point `REPORTS` at the extracted, verified originals. Run the commands separately so a successful query cannot hide an earlier failure.

```sh
keelume --version
keelume impact --base "$BASE" --head "$TESTED" --format json
python3 -B tools/keelume_evidence.py check "$BASE" "$TESTED" "$REPORTS"
```

The receiver passes the original map to Keelume. **Only the producer uses `bind`.** Keep each raw exit status and JSON result separately, outside the originals. Check JSON schema 3, project `trail-core`, both full SHAs, policy presence and `evidence_map_sha256`. Trace a requirement through `matches[].input_index` to `inputs[]`, the check ID and logged SHA-256. Verify `mapped_import`. A matching map alone proves neither execution nor provenance. Identical XML can recur on different commits.

| Result | Maintainer action |
|---|---|
| `impact` exits 0 | Read additions, removals, changed statements and `needs_review`. Establish a new baseline by independent review on first adoption. |
| `check` exits 0 | Inspect `unlisted_failures` and native job results before relying on the declared passes. The advisory job checks the original map hash and mapped input sources and flags unlisted failures even on exit 0. |
| Exit 1 | Inspect the failed required cases and native logs. |
| Exit 2 | Read every gap and failure. A conflict, missing execution or ambiguous case differs from passing evidence with `needs_review=true`. Preserve the latter as a policy decision. |
| Exit 3, missing output or incomplete delivery | No usable check. Discard stale results. The separate policy comparison may still be available. |

Review manifest changes explicitly. Compare [invalid inputs and expected codes](../fixtures/event-2-draft/invalid/), [wire policy](../.keelume/invariants/INV-wire-rejections.toml) and `wire.xml` by exact name, once each. Inspect bytes and meanings even when names agree. Check the [CAS trace](../fixtures/event-2-draft/cas/trace.json), stored historical answers and reader controls in the same way. Explain any deliberate exclusion by name.

## Rollout and exit criteria

**Now — record and compare.** The previous two reports covered 13 rejections and two histories. Replaying many deliveries with unchanged case sets established compatibility but gave little information about lost coverage. Keep the existing native gates and release selection. Make reviewers account for behavior across all milestones. Adding an external project, framework, hosted store or product dependency is unnecessary.

**At consequential changes — measure.** Count a PR once across retries. Record the native decision before consulting the comparison. Sample a change to persisted data or compatibility, a test or fixture refactor and a change to reading or recovery. Include real cross-agent receipt without access to the author's chat. Track additional findings, missed losses, false alarms, investigation time, policy edits, reruns, artifact availability and CI minutes. Track docs-only work separately. Exercises with omitted cases, paired policy deletion, mixed batches, failed final jobs and unchanged names are controls. They cannot establish long-term savings.

**Before requiring a P0 check — make a separate reviewed decision.** Prioritize historical reads, recovery and compatibility. Require repeatable detection of the targeted losses, a verified approval path for replacements including owner-authored changes, reliable producer identity, and measured benefit relative to upkeep. Exercise missing reports and hosts, retries, first adoption, changed baselines, an unavailable tool, docs-only classification, a real merge and offline release selection. Separate required platforms by independent check IDs or isolated invocations with a fixed roster. A merged set of host reports can mask a missing result. Keep unverified paths advisory. Change branch protection and release eligibility together only after that decision.

**Retention and rollback.** Before making long-lived release claims, archive the exact main comparison, original map and XML, provenance, hashes, tool version, native outcomes and reviewed exceptions with the corresponding release evidence. Verify a clean replay after expiry of CI artifacts. This is future release work. Current candidates retain their [existing selection rules](native-candidate.md). For an upgrade verify official bytes and version, replay a known batch and negative controls, and review schema and exit changes. If evidence is unreliable or costs exceed its value, suspend the advisory job and optional reporting through a reviewed change. Keep native tests, the inventory and policy history. Reassess at a new downstream dependency, format migration or distribution boundary.
