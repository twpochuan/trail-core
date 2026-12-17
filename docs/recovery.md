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

The backup result describes the exact snapshot. The preceding check on a live writer may describe an earlier state. Compare the snapshot and isolated reports, the event export, expected heads and ref targets against retained records. Keep the snapshot sealed. With publication stopped, replay known accepted requests only on the isolated copy and compare the replies and unchanged ref state. An unknown request can perform a new write.

Backup and restore use the same verified copy operation. SQLite reads a consistent snapshot, including committed WAL entries. The copy opens in a temporary file and passes the full check before publication under `trail.sqlite3`. Existing destination databases and journal files are refused. Interruptions can leave private `.backup-*` files. Never promote one manually. Recheck any published copy after an interruption. Confirm the desired journal mode before resuming service.

[Retained event cuts](event-pages.md#storage-and-trust) survive verified backups and index rebuilds. Their membership and boundaries cannot be inferred from the final graph. Compare a saved request against the restored copy before resuming. If its cut is unavailable, preserve the gap and start a fresh read. A packet import into a new authority cannot restore a cursor. Older schema-1 tools can copy the optional tables but cannot verify the captured history. Run the current check on the restored copy before relying on a saved cut. When [applying additions](event-pages.md#catch-up-after-a-completed-read), keep the last applied source cut A and the pending upper source cut B with the replica until the import succeeds and the checkpoint advances. Both tokens come from the source. After a lost reply, replay exactly that interval or start over in a fresh replica. A page cursor alone cannot establish what the replica has committed.

Opening a recognized WP-01 store normally migrates it, including on `store check`. To preserve an original archive, use `store restore` first. The copy operation opens the source read-only and migrates the isolated copy. Unknown schema versions are rejected.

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

The snapshot retains the same authority. If generation 1 was backed up and the live writer cleared the ref at generation 2 afterward, the restored writer could issue a conflicting generation 2. Retire the old writer. Compare the backup with the last confirmed generations, receipts and any later effects. Prefer a newer verified snapshot when available. Reconcile later operations in their original order with the application owner. If any interval is unknown, keep the restore isolated. For a writable peer, initialize a fresh store and import only permitted events.

Run the [CLI rehearsal](../tests/recovery.py) with `python3 -B tests/recovery.py --bin target/debug/trail`. The [Rust cases](../crates/trail-store/src/recovery.rs) additionally compare both brief projections and older review receipts under an active WAL reader.

## Retry a write after losing the reply

Save the complete request durably **before** sending it. Record which local authority received it. A timeout or a broken output pipe can follow a commit. Treat an unknown outcome separately from an explicit rejection. Stop on integrity errors and follow the recovery procedure above.

**Retry only while the original intent remains authorized.** If the first attempt never committed, a retry can perform the first successful write. For example, a CAS rejected with `target_not_found` can succeed after the target arrives.

| Operation | Success | Explicit rejection | Missing reply |
|---|---|---|---|
| `event ingest` | Save the coordinate. | Correct an invalid body or supply missing parents. Investigate a conflicting creation. | Resend the exact body including the original object key. Compare the returned coordinate and read the exact revision. |
| `event import` | Record the inserted count. | A rejected packet admits no new members. Fix the cause before resubmission. | Resend the saved packet. Only missing members are inserted. Zero on retry cannot tell you how many the first delivery inserted. |
| `ref cas` | Save the request and receipt. | On `generation_conflict`, read the current ref and reassess. On `request_id_conflict`, recover the original intent. | Repeat the same caller, request ID and entire intent at the same authority. An accepted request returns its original receipt even after another write. Use `ref get` for the present value. |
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
