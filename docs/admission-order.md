# When would a local admission log help?

**Keep selected [observations](independent-reader.md) for now.** Decide before accumulating long-lived history whether an application must reconstruct the local event set between captures. Recording can start later, but earlier gaps stay unknown. The [study](../tools/study_admissions.py) runs in isolation and leaves the product schema, write path and exchange format unchanged.

| Question | Evidence required |
|---|---|
| Which evidence and objections appeared in a saved report? | Authorized packet, coordinates, Git inputs and observed output at that cut. |
| Had a review arrived by the third successful addition since a known baseline? | Baseline plus a complete local sequence of atomic additions through that batch, or a capture at that exact cut. Keep the bodies to read the review. |
| Which report could an agent have opened at a clock time? | Also establish the mapping from time to a committed snapshot, Git inputs and visibility rules. |
| Did the agent actually read it or adopt it? | Separate read evidence or an adoption record with the ref, receipt and applicable policy. |

## Two histories with the same observations

The experiment labels five synthetic revisions A through E in ascending digest order. A backup contains A and B. This is cut zero. Their earlier admission order is unknown. Two isolated writers continue from that backup with the same authority.

| Writer | First addition | Second addition | Final set |
|---|---|---|---|
| Left | D, E together | C | A, B, C, D, E |
| Right | C | D, E together | A, B, C, D, E |

The initial and final sets match, yet only the right writer had C after the first addition. Sorting the final digests loses this distinction. Even the authority and local sequence together can name different cuts after [restoring a backup](recovery.md#before-resuming-publication). Keep the two histories separate and identify the surviving writer before relying on its order.

Each transaction that adds revisions also records one row with the authority, a local sequence and the sorted set of new IDs. The left writer receives E and D, receives both again, then receives D, C and C. Three deliveries produce two rows. The complete retry adds nothing and the mixed delivery records only C. Rolling back a staged batch removes both its new facts and its order record. There is no partial cut inside a batch.

## When the order of adoption matters

The [M3 read plan](m3-history-reads.md#decide-what-must-survive) starts with event history. The experiment above records only additions. Consider a decision D already present in both stores. One store receives an objection and then adopts D. The other adopts D and then receives the same objection. The final event packets, ref targets and generations can agree. Even the sequence of event additions can agree. Only the first store had the objection at adoption.

If a reader needs that distinction, place each relevant ref change, including a clear, in the same local order as event admissions or bind it atomically to the corresponding event cut. A snapshot taken just before the ref update can miss a concurrent import. Preserve the applicable policy and actual inputs separately when the question concerns what an agent saw or why it acted. A history of arrivals cannot establish either fact.

## Reproduce the cost comparison

```sh
python3 -B tools/study_admissions.py
```

The script checks the example, then writes 1,000 distinct 256-byte synthetic bodies with SHA-256 IDs into disposable SQLite databases. Both variants assume the same externally retained observations, whose capture costs are excluded. Only the second variant stores batch rows. Every run uses WAL, 4 KiB pages, full synchronization and no automatic checkpoints. Times cover insertion and commit. WAL length before close estimates journal traffic after schema setup. Database length after close includes the schema. Neither length measures physical device writes.

Medians of three trials per variant, alternating order, on macOS 15.6.1 arm64 with Python 3.12.13 and SQLite 3.53.2.

| Rows per commit | Batch rows | Database bytes | WAL bytes | Total ms |
|---:|---:|---:|---:|---:|
| 1 | 0 | 446,464 | 10,897,432 | 131.965 |
| 1 | 1,000 | 577,536 | 15,239,912 | 214.379 |
| 25 | 0 | 446,464 | 2,624,472 | 18.170 |
| 25 | 40 | 532,480 | 2,871,672 | 23.020 |

Recording added 128 KiB to the final database for single writes and 84 KiB for groups of 25. It added 4,342,480 and 247,200 WAL bytes respectively. Timings varied across trials. These figures describe Python and a minimal table with no production validation, projections or concurrent writers. Use a real application's transaction sizes and retention period to budget storage.

Revisit optional recording if an audit must answer questions about uncaptured cuts, or if retaining enough separate snapshots costs more than a baseline and additions. First establish a continuous writer history, access rules and a retention budget. Even IDs alone reveal which revisions arrived together and can be matched to other exports. Protect backups accordingly. After a gap, establish a new baseline and mark the missing interval unknown.
