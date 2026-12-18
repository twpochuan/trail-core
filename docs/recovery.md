# Verify and recover a local authority

A backup contains committed events, retained event cuts, the authority ID, local refs, their generations and accepted CAS requests and replies. It can contain restricted text, past decisions and caller identities. Keep snapshots outside the checkout, under the same access controls as the original store. Preserve the [Git objects and observation inputs](independent-reader.md#capture-the-inputs) separately.

## Take a snapshot and rehearse recovery

Choose a fresh private directory on a filesystem supporting hard links for each destination. Keep other processes out of those directories.

```sh
trail --store "$LIVE" store check
trail --store "$LIVE" store backup "$SNAPSHOT"
trail --store "$SNAPSHOT" store check
trail --store "$SNAPSHOT" store restore "$ISOLATED"
trail --store "$ISOLATED" store check
trail --store "$ISOLATED" ref get refs/work/restore
```

Check the exit status after each step. A successful check, backup or restore prints a JSON object such as

```json
{"code":"ok","store_id":"11111111-1111-4111-8111-111111111111","events":4,"refs":1,"receipts":2}
```

The backup result describes the exact snapshot. The preceding check on a live writer may describe an earlier state. Compare the snapshot and isolated reports, the event export, expected heads and ref targets against retained records. Keep the snapshot sealed. Inspect accepted requests on the isolated copy using [receipt lookup](#inspect-a-lost-cas-reply). Compare the original intents and replies with retained records. An unknown CAS request can perform a new write.

Backup and restore use the same verified copy operation. SQLite reads a consistent snapshot, including committed WAL entries. The copy opens in a temporary file and passes the full check before publication under `trail.sqlite3`. Existing destination databases and journal files are refused. Interruptions can leave private `.backup-*` files. Never promote one manually. Recheck any published copy after an interruption. Confirm the desired journal mode before resuming service.

[Retained event cuts](event-pages.md#storage-and-trust) survive verified backups and index rebuilds. Their membership and boundaries cannot be inferred from the final graph. Compare a saved request against the restored copy before resuming. If its cut is unavailable, preserve the gap and start a fresh read. A packet import into a new authority cannot restore a cursor. Older schema-1 tools can copy the optional tables but cannot verify the captured history. Run the current check on the restored copy before relying on a saved cut. When [applying additions](event-pages.md#catch-up-after-a-completed-read), keep the last applied source cut A and the pending upper source cut B with the replica until the import succeeds and the checkpoint advances. Both tokens come from the source. After a lost reply, replay exactly that interval or start over in a fresh replica. A page cursor alone cannot establish what the replica has committed.

## Upgrade an unversioned store

**Stop WP-01 writers before migration.** Preserve the original database and its journal files. Opening a recognized WP-01 store normally migrates it, including on `store check`. Use `store restore` first with a fresh, isolated destination. It opens the source read-only and migrates only the copy. Keep obsolete writers away from the new path. Check the copy with the current CLI and compare exact revisions and lookups before resuming with the new writer. Receipt inspection refuses an unversioned store. Unknown schema versions are rejected.

In the [local rehearsal](conformance.md#rehearse-an-upgrade), the WP-01 executable at `dd4ac82` could still read D1 and successfully insert S1 into an upgraded disposable copy. The alias lookup for `notes` missed S1. The current `store check` returned `index_mismatch`. After rebuilding, the alias resolved to S1 and both the earlier cut and exact revision bytes were intact. If an obsolete writer may have run, stop publication and preserve the affected files. Follow the diagnosis below before considering repair.

## Diagnose a failed check

The checker reads one SQLite snapshot. It recomputes canonical bytes and IDs, replays event admission with parent checks in a separate in-memory store, replays accepted requests in generation order and compares replies, local targets and generations. It checks SQLite foreign keys, runs `PRAGMA integrity_check` for physical consistency and compares event metadata, parents, heads, edges, string annotations, anchors and the presence of the named lookup indexes. Finally it checks the optional capture tables, verifies contiguous membership and recomputes each boundary digest in order. Memory grows with retained history. Ordinary opens of current stores skip these full checks.

If an event disappears, surviving events can still replay successfully. A parent link or an indexed assertion can be the last evidence that the missing revision existed. Before rebuilding lookups or migrating WP-01, the store checks these local references. An unresolved external citation remains valid. Detecting a consistent rollback or the loss of an event with no remaining trace requires an external record.

A verified copy describes the destination. SQLite can reconstruct physical indexes during copying. Check the source separately when diagnosing the original. Ordinary `event export` reads stored IDs and bodies without verifying the history. Use a verified, isolated snapshot for an export that must match the check.

A failure exits nonzero with a JSON `code` and diagnostic on stderr. A stopped check leaves later stages unverified.

| Code | Action |
|---|---|
| `history_inconsistent` | A local reference points to a missing event. Either the history or the reference may be damaged. Stop writes and preserve the original, including journal files. Compare with a trusted backup or external records. Rebuild, migration and verified copies refuse to discard this evidence. |
| `sqlite_integrity_error` | Isolate the store. Inspect the SQLite diagnostics and compare with a known good backup before deciding how to recover. Do not assume that only a lookup is damaged. |
| `index_mismatch` | Event and receipt replay, local references and SQLite checks passed, but a derived lookup differs. The final cut verification has not run yet. Preserve the original, run `trail --store "$LIVE" store rebuild` and reopen with `store check`. Rebuild verifies durable records and references, rebuilds lookups and checks the result within one writer transaction. Success prints `{"code":"ok"}`. |
| `damaged_history` | Stop writes. Event identity, ancestry, receipt replay, local ref state or retained cut verification failed. Recover from a verified snapshot. |
| `store_database` | Verification could not finish. Check the reported stage. Missing authority, events, refs or receipts require a verified backup. |
| `store_busy`, `store_io`, `store_permission_denied` | Resolve the lock, storage or permission issue before repeating the operation. |
| `unsupported_store_schema`, `backup_exists` | Use a reader for that version or choose a fresh destination respectively. |

## Before resuming publication

Check permissions on the destination directory, database and any WAL or shared-memory files. A successful `store check` can coexist with read-only `-wal` or `-shm` files that prevent writing. Keep the files together. Never delete live side files to resolve a permissions problem.

The snapshot retains the same authority. If generation 1 was backed up and the live writer cleared the ref at generation 2 afterward, the restored writer could issue a conflicting generation 2. Retire the old writer. Compare the backup with the last confirmed generations, receipts and any later effects. Prefer a newer verified snapshot when available. Reconcile later operations in their original order with the application owner. If any interval is unknown, keep the restore isolated. For a writable peer, initialize a fresh store and import only permitted events.

Run the [CLI rehearsal](../tests/recovery.py) with `python3 -B tests/recovery.py --bin target/debug/trail`. The [Rust cases](../crates/trail-store/src/recovery.rs) additionally compare both brief projections and older review receipts under an active WAL reader.

## Inspect a lost CAS reply

Use `trail --store DIR ref receipt FILE` (or `-` for standard input) or `Store::read_ref_receipt(dir, request_bytes)` when the caller may inspect local records but should not issue another write. Save the expected authority ID with the original request. Obtain it from a trusted `store check` report or `Store::store_id()` before sending the CAS. A reopened path can point to another authority.

The request uses the [control JSON profile](m1-contract.md) with exactly four fields. Supply the authority's lowercase UUID in `store_id` and the original nonempty strings in `caller` and `request_id`.

```json
{"op":"receipt","store_id":"11111111-1111-4111-8111-111111111111","caller":"alex","request_id":"A"}
```

A successful lookup returns the code `ok`, the three identifiers and a `receipt` field. Check the result before taking action.

- An object contains the accepted CAS request in `intent` and its original result in `reply`. Compare the entire intent with the saved request. The caller and request ID pair applies across all keys at this authority. After `request_id_conflict`, lookup still returns the earlier accepted intent. Use `ref get` for the present value.
- `null` means no accepted receipt was visible in this snapshot. A rejected, unsubmitted or still pending request can have the same result. A restored copy can also predate acceptance. Check other retained records before deciding whether to retry.
- A different authority returns `authority_mismatch`. Invalid fields return `invalid_request` on a valid store. The decoder can also report `resource_limit`. Database errors and unsupported schemas leave the answer unknown.

The lookup opens a read-only SQLite connection, checks the authority and reads one receipt in a single transaction. It never attempts CAS or migrates an unversioned database. On WAL stores SQLite may need to create `-wal` and `-shm` files. When they are missing and the directory is read-only, inspection can fail with `store_permission_denied`. Keep a sealed archive intact and inspect an isolated copy.

Ordinary inspection assumes an intact store. It can return a damaged receipt that still parses as JSON. If integrity is in doubt, use `store check` on an isolated current-schema copy and compare with independent records. The expected ID guards this lookup only. It cannot identify which copy an earlier CAS reached. Divergent restores can each accept a different intent for the same caller and request ID. Caller names do not authenticate users. Restrict access to the entire store, including prior intents and targets.

Try this with jq in a disposable store. The first lookup finds no acceptance even though the target is present. After losing the reply and clearing the ref, the second lookup still returns generation 1.

```sh
(
set -eu
work=$(mktemp -d)
trail() { target/debug/trail --store "$work/store" "$@"; }
trail init
claim=fixtures/event-2-draft/cas/claim.json
trail store check > "$work/authority"
jq --slurpfile db "$work/authority" '{op:"receipt",store_id:$db[0].store_id,caller,request_id}' \
  "$claim" > "$work/query"
trail event ingest fixtures/event-2-draft/valid/D1.json
trail ref receipt "$work/query" > "$work/reply"
jq -se 'length == 1 and (.[0] | has("receipt") and .receipt == null)' "$work/reply"
trail ref cas "$claim" > /dev/null
jq '.request_id="B" | .expected_generation=1 | .target=null' "$claim" > "$work/clear"
trail ref cas "$work/clear"
trail ref receipt "$work/query" > "$work/reply"
jq -se --slurpfile claim "$claim" \
  'length == 1 and .[0].receipt.intent == $claim[0] and .[0].receipt.reply.generation == 1' "$work/reply"
trail ref get refs/work/restore > "$work/current"
jq -se 'length == 1 and (.[0] | .generation == 2 and has("target") and .target == null)' "$work/current"
)
```

Run `python3 -B tests/store_exchange.py --bin target/debug/trail --group receipt` for both journal modes. The tests include a rejected request that could now succeed and inspection while another connection holds a writer reservation.

## Retry a write after losing the reply

Save the complete request durably **before** sending it. Record which local authority received it. A timeout or a broken output pipe can follow a commit. Treat an unknown outcome separately from an explicit rejection. Stop on integrity errors and follow the recovery procedure above.

**Retry only while the original intent remains authorized.** If the first attempt never committed, a retry can perform the first successful write. For example, a CAS rejected with `target_not_found` can succeed after the target arrives.

| Operation | Success | Explicit rejection | Missing reply |
|---|---|---|---|
| `event ingest` | Save the coordinate. | Correct an invalid body or supply missing parents. Investigate a conflicting creation. | Resend the exact body including the original object key. Compare the returned coordinate and read the exact revision. |
| `event import` | Record the inserted count. | A rejected packet admits no new members. Fix the cause before resubmission. | Resend the saved packet. Only missing members are inserted. Zero on retry cannot tell you how many the first delivery inserted. |
| `ref cas` | Save the request and receipt. | On `generation_conflict`, read the current ref and reassess. On `request_id_conflict`, recover the original intent. | Use [receipt lookup](#inspect-a-lost-cas-reply) to check acceptance. Only retry the same caller, ID and intent at the same authority if a first write would still be appropriate. Use `ref get` for the present value. |
| `brief source`, `decide`, `review` | Save the coordinate and exact body. | Correct the rejected input and check the intended parent and pins. | Without a parent, each creation allocates a new key. Reconcile with retained records before trying again. A revision needs the same exact parent and identical inputs, including fixed Git commits for a source. |

For automatic creation retries, prepare a full event with a stable object key. Identical text can describe separate observations. Never infer identity from text. Try the following from the checkout with a built CLI in a disposable directory.

```sh
(
set -eu
work=$(mktemp -d)
trail() { target/debug/trail --store "$work/store" "$@"; }
trail init
cp fixtures/event-2-draft/valid/D1.json "$work/body.json"
cp fixtures/event-2-draft/cas/claim.json "$work/request.json"
trail event ingest "$work/body.json" > /dev/null
trail event ingest "$work/body.json"
trail ref cas "$work/request.json" > /dev/null
trail ref cas "$work/request.json"
trail store check
)
```

Expect one event, one ref and one receipt. Run `python3 -B tests/store_exchange.py --bin target/debug/trail --group retry` for simultaneous resends, partial overlap, changed intent and parentless creation. The [restore rehearsal](../tests/recovery.py) shows why the same authority ID alone is insufficient after a restore. Two isolated writers can issue generation 2 with different targets and each pass its own integrity check.

## Failure boundaries

After `cargo build --locked`, run `python3 -B tests/interruptions.py --bin target/debug/trail` on Linux or macOS. The [test](../tests/interruptions.py) uses disposable stores. It holds a rollback-journal reader open and terminates the child CLI after SQLite starts writing the journal, while the reader prevents commit. It checks the pre-operation state after reopening and retries migration, single-event ingestion, packet import, CAS and rebuild. A separate writer has a 256 KiB file limit and must report a storage error without admitting a partial event.

For the default WAL, the test truncates the log in a disposable store and limits just the writer to one frame. It requires termination by `SIGXFSZ`, exactly one frame and a zero commit marker. After reopening it compares the pre-write events, heads, refs and receipts. For a separate successful attempt it discards stdout, compares a held reader's old snapshot with a fresh reader's new state and checks the reply and state on retry. An interrupted rebuild must leave the original lookup defect visible until a successful retry.

For the first and a later event capture, each journal mode is interrupted during the write. Reopening must show the prior boundaries and membership or no tables on first use. Retrying captures all additions together.

For backup, one child hits the file limit and another is terminated after a nonempty temporary snapshot appears. Neither may publish the final database name. A fresh backup must verify successfully. These exercises cover selected process exits and a file size limit. They leave power loss, device failure, network filesystems and other interruption points unmeasured.
