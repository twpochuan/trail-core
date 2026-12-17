# Compatibility and replay cases

Use the [M1 contract](m1-contract.md) to implement a reader or writer. The [fixture directory](../fixtures/event-2-draft) supplies the inputs and expected results without a Rust dependency. The [recorded handoff](git-handoff.md) covers real Git objects. The S1 pin in the paper example is illustrative.

## Read and write matrix

| Layer | Read | Write |
|---|---|---|
| Event body | `trail-core/event/2-draft` at its original coordinate | The same tag and canonical bytes, including unfamiliar annotations and supported extensions |
| Exchange envelope | `trail-core/packet/1`, with independently checked body IDs | The same tag, one record per revision in digest order. Local refs and receipts stay with the issuing authority. |
| SQLite | Schema 1. Ordinary opens migrate a recognized [unversioned WP-01 store](../fixtures/wp-01.sql). Restore migrates only the copy. Receipt inspection refuses it. | Current writes use schema 1. [Retire WP-01 writers](recovery.md#upgrade-an-unversioned-store) before migration. |
| Retained event cuts | `event page` uses a saved local cut. Missing cuts fail explicitly. | `event cut` adds optional membership and boundary tables. Event exchange omits them. |
| Native package | [Verify the manifest and archive](native-candidate.md) for the selected source commit and host. | The package version follows release selection independently of the wire and SQLite versions. |

The event tag participates in its digest. Reject other event or packet tags with `unsupported_event_format` or `unsupported_packet_format`. An unknown store schema returns `unsupported_store_schema`. A future encoding needs its own examples and explicit support before a writer can use it.

## Reproduce the bytes

Read S1, D1, R1 and R2 in order from [valid](../fixtures/event-2-draft/valid). For each JSON input compare the canonical UTF-8 bytes with its `.jcs` file and the SHA-256 ID with [ids.json](../fixtures/event-2-draft/valid/ids.json). Exclude the final LF added by the CLI for display. The independent Python reader checks these bytes against the examples in the contract. It checks the lexical profile here, while the store enforces the full admission rules.

Each name in [invalid/expected.json](../fixtures/event-2-draft/invalid/expected.json) points to a complete file in that directory. Feed its bytes directly into the event decoder and compare the error code. Parsing and serializing the input first can lose duplicate names or number spellings. One file contains a malformed UTF-8 byte.

## Replay local CAS

Use [cas/trace.json](../fixtures/event-2-draft/cas/trace.json) with a fresh authority. Load the listed `events` from `valid` and compare the named ref with `initial`. Apply `steps` in order, reopening the authority between calls. Compare each `reply` and any explicit `state` checkpoint. Replaying the clear returns its generation-2 receipt while the ref stays at generation 3. A fresh rejected request can reuse its ID.

At `before_race`, send both `race.requests` concurrently. Preserve request order in the reply array regardless of completion order. The replies and observed final ref must jointly match one entry in `race.outcomes`. Retry the winning request after reopening. Its original reply and the final ref must both remain unchanged.

For a [receipt inspection](recovery.md#inspect-a-lost-cas-reply), keep the expected authority ID and the caller and request ID from the original CAS. An accepted request returns its intent and reply even after another update. Rejecting a fresh request creates no receipt. After `request_id_conflict`, lookup returns the earlier accepted intent and reply for that caller and ID. The [receipt group](../tests/store_exchange.py) checks these cases under both journal modes.

## Run locally

The first two commands use Python alone. The exchange generator emits one packet, delivery batches and expected observations for an independent implementation. The CLI runs use disposable stores. Git comparisons require full history and Git with `--no-lazy-fetch`.

```sh
python3 -B tests/wire_fixtures.py
python3 -B tests/exchange_histories.py --emit
cargo build --locked
python3 -B tests/wire_fixtures.py --bin target/debug/trail
python3 -B tests/store_exchange.py --bin target/debug/trail --group all
python3 -B tests/exchange_histories.py --bin target/debug/trail --git git
python3 -B tests/history_reads.py --bin target/debug/trail
python3 -B tests/event_pages.py --bin target/debug/trail
python3 -B tests/event_changes.py --bin target/debug/trail
python3 -B tests/reconstruction.py --bin target/debug/trail
```

The [selected-cut reference](m3-history-reads.md#two-readers-one-correction) checks two full replays against pinned answers, then distinguishes two histories with the same final export. The [page checks](event-pages.md) exercise separate CLI processes across a write and compare observations at both cuts. The [incremental reader](../tests/event_changes.py) verifies whole-interval publication after a split delivery. The [reconstruction checks](m3-history-reads.md#what-can-a-new-reader-recover) compare application answers with explicit expectations after exchange, rebuild and redelivery. Foundation runs these four scripts on all four platforms outside the two optional JUnit reports.

The packet group checks atomic rejection of a valid new event mixed with a bad digest, conflicting creation or missing parent. The three-store replay checks reordered and split delivery, duplicate transfers, a fork and merge, an ambiguous alias and a citation resolved only by its exact target. It compares exports, heads, incoming edges, alias matches and brief reports before and after rebuilding indexes. Equal exports do not establish when evidence reached each store.

## Rehearse an upgrade

Run the [cross-version test](../tests/read_upgrade.py) locally in a full checkout. It builds a history with actual older CLIs. The script creates disposable stores and accepts only executable paths. The example uses Bash, Git, tar and the pinned Rust toolchains (1.97.1 for WP-01 and 1.100.1 for the others). Each historical checkout uses its own target and build directories. This prevents reuse between revisions with the same crate version and keeps cleanup away from a shared build cache. The temporary directory retains the historical sources and executables. Foundation uses the current build and the SQL fixture on each platform. It does not build all four earlier versions.

```bash
(
set -eo pipefail
cargo build --locked --target-dir target
work=$(mktemp -d)
for rev in dd4ac829911efdafe3d66d817956bf99a36eeee5 \
           99eae3b7bb9523fc8a283065fe6838ca9a30f490 \
           6d61f1320c7bd59aed1967ee0790af5eb6fe4fa6 \
           2aee76e1f8cf2bf6b613a930e54ef1f678330fc7; do
  mkdir "$work/$rev"
  git archive "$rev" | tar -xf - -C "$work/$rev"
  (
    cd "$work/$rev"
    export CARGO_BUILD_BUILD_DIR="$PWD/target"
    cargo build --release --locked --target-dir target
    cp target/release/trail "../${rev:0:7}"
    cargo clean --target-dir target
  )
done
python3 -B tests/read_upgrade.py --bin target/debug/trail \
  --wp01 "$work/dd4ac82" --before "$work/99eae3b" \
  --fixed "$work/6d61f13" --delta "$work/2aee76e"
)
```

| Build | Check |
|---|---|
| WP-01 `dd4ac82` | Preserve the unversioned source. Upgrade an isolated copy, reopen D1 by its original coordinate and exercise the [obsolete writer hazard](recovery.md#upgrade-an-unversioned-store) only there. |
| Before M3 `99eae3b` | Create a schema-1 store and an accepted request. This build rejects `event cut`. It can still add events, replay a receipt and copy retained cuts without validating them. |
| Fixed pages `6d61f13` | Pause a question query. Reject the newer interval query. |
| Intervals `2aee76e` | Capture additions, pause between two change pages and reject the newer receipt command. |
| Current checkout | Read the original accepted intent after clearing the ref. The clear leaves the event cut unchanged. After a later write and a rebuild by the older schema-1 binary, verify both the live store and its backup. Resume both cursors, check the subsequent interval, verify the cleared ref and both receipts, and read all seven revisions by their original coordinates. |

The schema-1 sequence starts with WAL and rollback journals in separate runs. A backup can use a different journal. Compare exports by digest order, revision IDs and canonical content. JSON object member order in a packet can differ across builds. Exact reads must return identical canonical event bytes. These examples cover selected commits and a single writer at a time. Protect the original and verify the restored copy before any real transition. A successful reopen by an older executable says little about the indexes or cuts it maintains.

## Optional Linux x64 evidence

Foundation keeps the native commands and their exit codes authoritative. The Linux x64 job sets `TRAIL_JUNIT_DIR` to a fresh directory outside the checkout. The wire and history scripts load the JUnit writer only when reporting is requested, after verification and cleanup. Each emits its digest only after the file closes successfully. The job verifies both digests before creating the map. The reader alone and the generator emit no report.

An XML write error or an unrepresentable filename makes the handoff unavailable without changing the script's exit code. Never rename a case for reporting. Job failures are still possible. All four runners resolve the upload action during setup, and the Linux x64 runner processes `GITHUB_OUTPUT` from the required native step even if a write left a partial line.

The job uploads `wire.xml`, `history.xml` and a producer-generated `map.json` as `native-linux-x64-<run>-<attempt>` for seven days. Only case identities and digests belong in the reports and map. No second test pass or Keelume installation is required in CI.

For an observation, verify the repository, workflow, event, run, attempt, numeric job ID and final native results first. Require one successful Linux x64 job with the expected compiler, default features, debug CLI, both original exit codes zero and successful upload. Match its checkout to the tested commit, the artifact ID and ZIP digest to GitHub, and the three original files to the logged SHA-256 values. Require both scripts' digest lines to agree with the final files. Discard incomplete batches and any batch with an unavailable report or conflicting diagnostics. Never reconstruct the map or substitute a different attempt.

Use the accepted base and the actual tested commit. For a PR, verify the merge commit's parents are the base and the submitted head, in order. For a push, use its own checkout and reports. Review the [committed policy](../.keelume/keelume.toml) and [case lists](../.keelume/invariants/) independently, especially on first adoption.

Compare the names and expected error codes in [invalid/expected.json](../fixtures/event-2-draft/invalid/expected.json) at both commits. Review additions, deletions, renames and changes to the fixture bytes. Require the tested manifest and the `invalid` cases in `wire.xml` to match exactly, with each name appearing once. The [wire policy](../.keelume/invariants/INV-wire-rejections.toml) should cover the same set. Record any deliberate policy exclusion by name and reason in the PR. Excluded cases still run and appear in the XML. Withhold acceptance of the evidence on any unexplained difference. A passing case missing from policy can disappear later without a removal notice. Never generate expectations from the received XML.

With [Keelume 4.0.1](https://github.com/twpochuan/keelume/releases/tag/v4.0.1) and the verified directory in `REPORTS`, retain each command's output and exit code separately.

```sh
keelume impact --base "$BASE" --head "$TESTED" --format json
keelume check --base "$BASE" --head "$TESTED" --format json \
  --evidence-map "$REPORTS/map.json" --evidence "wire_linux_x64=$REPORTS/wire.xml" \
  --evidence "history_linux_x64=$REPORTS/history.xml"
```

Follow `requirements[].matches[].input_index` to the check and digest in `inputs`. Review gaps, removals and statement changes. Reject any batch with `unlisted_failures` even when the reported cases pass. Exit 3 gives no verdict. A passing report cannot establish assertion strength, fixture content or coverage on other platforms. This observation has no role in merge or release selection. To retire it, remove the policy, report writer, reporting calls and workflow changes together. Keep the native completion and import count checks.

For the first five distinct PRs on the full CI path, record the Git and native CI decision before consulting Keelume. Count each PR once across revisions and retries, including failed deliveries. Record additional findings, false alarms, time to locate gaps, policy upkeep and reruns. Track documentation-only runs separately. If no sampled PR changes relevant tests or fixtures, the sample is inconclusive. Retire reporting if a representative trial shows no net benefit.

## Full exports as a reference for paging

The [late review case](../tests/exchange_histories.py) uses the full [handoff packet](../fixtures/git-handoff/events.json) and the same packet without its review. The earlier digest order is `9758…`, `cefd…`. After the review arrives it is `9758…`, `a562…`, `cefd…`. The maximum stays the same. No event would pass a filter for a digest greater than the previous maximum.

| Case | Complete packet reference | Expected behavior across requests |
|---|---|---|
| Insert after reading the first item | Taking the second live item would yield the review in place of the decision. Finishing the retained earlier packet yields exactly the source and decision. | A reader finishing the earlier snapshot must deliver both original records without mixing snapshots. |
| Disconnect and retry | Receiving the first item twice inserts one event and then zero. The retained remainder completes the earlier set. | Resume from an acknowledged position or explicitly request a fresh baseline. Repeating the last delivery must preserve the result. |
| Catch up | A complete later packet adds just the missing review. The resulting export matches all three records. | A separate catch-up must find the late review even though its digest sorts before the last item. |
| Parent prerequisites | [Packet cases](../tests/store_exchange.py) reject a missing parent atomically. Reversed batches with all required parents in the store or batch succeed. | Preserve ancestry across boundaries. A failed admission cannot advance the acknowledged position. |
| Rebuild | Rebuilding and redelivering the full packet inserts zero events and preserves all three records. | After rebuild, resume only if the saved position still identifies the same snapshot and remainder. Otherwise signal the need for a new baseline. |

The original packet reference splits retained inputs in memory. The [fixed read cases](../tests/event_pages.py) also exercise actual CLI pages and saved positions across writes, process restarts, index rebuilds and divergent restores. The [incremental checks](../tests/event_changes.py) discover the late review from a retained interval. They simulate interrupted delivery and lost acknowledgement through separate CLI calls on local stores. They exercise no network transport.

## Reproduce the multi-parent cases

Run `cargo test --locked -p trail-store tests::merges -- --nocapture`. The [fixed graph](../crates/trail-store/src/tests/merges.rs) has twelve revisions, numbered in parent-first order. For each node an independent calculation combines its parents and their ancestors into a bit set. Each of 286 pairs and triples starts from the same graph. The store must accept 29, reject the other 257 as related and preserve all existing events and heads on rejection.

Batch seeds `0x084`, `0x249` and `0x52a` mark the node numbers after which to split. Each batch arrives in reverse order and is repeated. The full packet and heads 10 and 11 must agree after receipt, index rebuild and verified backup and restore. The seeds and parent list reproduce every input without a random generator. The [offline model](lean.md#history-and-pins) explains why merging only heads permits a shortcut.
