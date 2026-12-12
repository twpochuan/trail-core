# Verify and recover a local authority

A backup contains committed events, the authority ID, local refs, their generations and accepted CAS requests and replies. It can contain restricted text, past decisions and caller identities. Keep snapshots outside the checkout, under the same access controls as the original store. Preserve the [Git objects and observation inputs](independent-reader.md#capture-the-inputs) separately.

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

Opening a recognized WP-01 store normally migrates it, including on `store check`. To preserve an original archive, use `store restore` first. The copy operation opens the source read-only and migrates the isolated copy. Unknown schema versions are rejected.

## Diagnose a failed check

The checker reads one SQLite snapshot. It recomputes canonical bytes and IDs, replays event admission with parent checks in a separate in-memory store, replays accepted requests in generation order and compares replies, local targets and generations. It checks SQLite foreign keys, runs `PRAGMA integrity_check` for physical consistency and compares event metadata, parents, heads, edges, string annotations, anchors and the presence of the named lookup indexes. Memory grows with retained history. Ordinary opens of current stores skip these full checks.

If an event disappears, surviving events can still replay successfully. A parent link or an indexed assertion can be the last evidence that the missing revision existed. Before rebuilding lookups or migrating WP-01, the store checks these local references. An unresolved external citation remains valid. Detecting a consistent rollback or the loss of an event with no remaining trace requires an external record.

A verified copy describes the destination. SQLite can reconstruct physical indexes during copying. Check the source separately when diagnosing the original. Ordinary `event export` reads stored IDs and bodies without verifying the history. Use a verified, isolated snapshot for an export that must match the check.

A failure exits nonzero with a JSON `code` and diagnostic on stderr. A stopped check leaves later stages unverified.

| Code | Action |
|---|---|
| `history_inconsistent` | A local reference points to a missing event. Either the history or the reference may be damaged. Stop writes and preserve the original, including journal files. Compare with a trusted backup or external records. Rebuild, migration and verified copies refuse to discard this evidence. |
| `sqlite_integrity_error` | Isolate the store. Inspect the SQLite diagnostics and compare with a known good backup before deciding how to recover. Do not assume that only a lookup is damaged. |
| `index_mismatch` | History replay, local references and SQLite checks passed, but a derived lookup differs. Preserve the original, run `trail --store "$LIVE" store rebuild` and reopen with `store check`. Rebuild verifies durable records and references, rebuilds lookups and checks the result within one writer transaction. Success prints `{"code":"ok"}`. |
| `damaged_history` | Stop writes. Event identity, ancestry, receipt replay or local ref state failed. Recover from a verified snapshot. |
| `store_database` | Verification could not finish. Check the reported stage. Missing authority, events, refs or receipts require a verified backup. |
| `store_busy`, `store_io`, `store_permission_denied` | Resolve the lock, storage or permission issue before repeating the operation. |
| `unsupported_store_schema`, `backup_exists` | Use a reader for that version or choose a fresh destination respectively. |

## Before resuming publication

The snapshot retains the same authority. If generation 1 was backed up and the live writer cleared the ref at generation 2 afterward, the restored writer could issue a conflicting generation 2. Retire the old writer. Compare the backup with the last confirmed generations, receipts and any later effects. Prefer a newer verified snapshot when available. Reconcile later operations in their original order with the application owner. If any interval is unknown, keep the restore isolated. For a writable peer, initialize a fresh store and import only permitted events.

Run the [CLI rehearsal](../tests/recovery.py) with `python3 -B tests/recovery.py --bin target/debug/trail`. The [Rust cases](../crates/trail-store/src/recovery.rs) additionally compare both brief projections and older review receipts under an active WAL reader.

## Failure boundaries

After `cargo build --locked`, run `python3 -B tests/interruptions.py --bin target/debug/trail` on Linux or macOS. The [test](../tests/interruptions.py) uses disposable stores. It holds a rollback-journal reader open and terminates the child CLI after SQLite starts writing the journal, while the reader prevents commit. It checks the pre-operation state after reopening and retries migration, single-event ingestion, packet import, CAS and rebuild. A separate writer has a 256 KiB file limit and must report a storage error without admitting a partial event.

For backup, the test observes a nonempty temporary snapshot during a large copy, terminates the child and checks that the final database name is absent. A new backup must verify successfully. These exercises cover selected process exits and a file size limit. They leave power loss, device failure, network filesystems and other interruption points unmeasured.
