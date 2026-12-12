# Local CLI workload baseline

[M2.5 scope](m2-5-hardening-plan.md#p1---reliability-measurement-and-independent-checks) · [Generator and measurements](../tools/measure_workload.py)

Run from a full checkout on macOS or Linux with Python 3.9+ and a Git executable supporting `--no-lazy-fetch`. Set `TRAIL_GIT` if needed. After dependencies are cached, the measurement stays offline. Each run creates two temporary WAL stores and removes them on exit.

```sh
cargo build --release --locked --offline
python3 -B tools/measure_workload.py --scale 100 --runs 3 > /tmp/trail-workload.json
```

At scale N the initial packet contains 7N + 4 events. It includes N unrelated objects, a chain with N steps, N successive two-way forks followed by merges, N decisions citing one [retained Git source](../fixtures/git-handoff/observation.json), N reviews of one decision, and one decision with N unresolved citations. Resending the packet must insert zero events. The path query must find the source and each citing decision, the changed file and every review. The peer replays the full export, rebuilds indexes and checks integrity. Its exported bytes must still match the sender's.

Finally two exporters and a writer start together on the original store. The writer imports N new objects. Each export must match the complete before or after snapshot. The JSON includes the overlap of the three measured command intervals. A positive overlap alone cannot establish how SQLite scheduled their transactions.

## Separate history size, matching reviews and update size

With `--reviews R`, scale N selects a different history. One source and one citing decision stay fixed. The next N objects include R reviews of the decision and N − R unrelated decisions. Matching reviews keep the same IDs and text when N grows. This mode replaces the concurrent operations with a single 415-byte packet and its retry on the original store. The two imports must insert one and zero events respectively. The final check must verify N + 3 events.

```sh
python3 -B tools/measure_workload.py --scale 100 --reviews 10 --runs 4 > /tmp/trail-small.json
python3 -B tools/measure_workload.py --scale 10000 --reviews 10 --runs 4 > /tmp/trail-large.json
python3 -B tools/measure_workload.py --scale 10000 --reviews 1000 --runs 4 > /tmp/trail-many.json
```

Local observation with the release CLI at `74ea240` on macOS 15.6.1 arm64, Rust 1.97.1, Git 2.46.0 and Python 3.12.13. Each run starts with fresh stores. Discard the first run per command as a warmup. Times are medians of the next three runs. The path report includes two evidence rows in every case. RSS is the highest peak reported by `wait4` across the three measured path invocations. It can reflect a Git child that the CLI waited for. It does not sum concurrent memory use. Store size sums file lengths after that query.

| Events | Reviews | Input bytes | Store KiB | Report bytes | Path ms | Path RSS MiB |
|---:|---:|---:|---:|---:|---:|---:|
| 102 | 10 | 41,052 | 144 | 8,857 | 67.29 | 4.41 |
| 10,002 | 10 | 3,763,452 | 9,664 | 8,857 | 72.86 | 5.50 |
| 10,002 | 1,000 | 3,973,332 | 10,384 | 691,957 | 88.03 | 10.98 |

Adding 9,900 unrelated events produced byte-identical reports (compare `operations.path.stdout_sha256`). At fixed event count, replacing 990 unrelated objects with reviews grew the output about 78 times. This also added edges and changed input size. The measurement includes process startup and Git. Rows scanned, model token counts and comprehension remain unknown.

| Events | Reviews | Full replay ms | Full resend ms | One new event ms | Retry one event ms |
|---:|---:|---:|---:|---:|---:|
| 102 | 10 | 13.78 | 5.25 | 4.87 | 4.31 |
| 10,002 | 10 | 419.89 | 80.15 | 6.40 | 4.97 |
| 10,002 | 1,000 | 467.41 | 84.84 | 6.82 | 5.85 |

Full replay sums `export.ms` and `replay.ms` within each run before taking the median. Full resend processes the entire initial packet again on its original store. The last two columns measure `update` and `update_resend` with the same input hash across all three histories. The caller already knows the new event. These timings exclude discovering changes and transporting data. They set no service targets.

## Repeated merges

The [merge check](../crates/trail-store/src/events.rs) can skip the recursive walk when every candidate parent is a head in the writer transaction. Any strict ancestor would already have a child. If even one parent has a child, the query walks the ancestry of **all** candidates and the same Rust antichain check decides whether to admit the merge. This relies on intact parent lookups. Historical parents remain valid when mutually incomparable.

We compared the release build at `0134274` with the same sources plus this query change. Both builds include SQLite integrity checking. On macOS 15.6.1 arm64 with Rust 1.97.1, Git 2.46.0 and Python 3.12.13, we alternated the two builds across three trials per scale. Times are medians in milliseconds. Full replay includes export and import into a fresh peer.

| Events | Merges | Operation | Before | After |
|---:|---:|---|---:|---:|
| 704 | 100 | Import | 46.49 | 35.34 |
| 3,504 | 500 | Import | 747.89 | 171.25 |
| 7,004 | 1,000 | Import | 2,349.68 | 355.62 |
| 7,004 | 1,000 | Full replay | 2,592.74 | 422.56 |
| 7,004 | 1,000 | Index rebuild | 2,399.77 | 417.03 |
| 7,004 | 1,000 | Integrity check | 2,218.00 | 207.94 |
| 7,004 | 1,000 | Duplicate import | 76.43 | 76.66 |

To repeat, use the mixed workload command at the top of this page without `--reviews`, with `--scale` set to 100, 500 and 1000 and `--bin` pointing to each release build. For each scale the six exports were byte-identical. A separate reachability calculation on a 12-revision graph agreed with both binaries on all 286 pairs and triples, accepting 29 and rejecting 257. The [regression cases](../crates/trail-store/src/lib.rs) cover incomparable historical parents and a group containing an ancestor.

These results apply to repeated forks and merges of one object. Duplicate import already skips admission of known events. Workloads with few merges or many historical parents can see much smaller gains.

## Earlier local observation at `89b34ff`

macOS 15.6.1 arm64, Rust 1.97.1 release profile, Git 2.46.0, Python 3.9.12. The initial 704 events used 363,435 input bytes. The concurrent update used 37,533 bytes. The measurements below give the median duration and highest reported peak RSS across three runs.

| Operation | Count | Stdout bytes | Median ms | Peak MiB | Store KiB |
|---|---:|---:|---:|---:|---:|
| Initial import | 704 | 17 | 48.69 | 8.30 | 1,092 |
| Duplicate import | 0 | 15 | 11.39 | 7.27 | 1,092 |
| Chain head | 1 | 192 | 5.25 | 2.97 | 1,092 |
| Merged head | 1 | 192 | 4.90 | 2.92 | 1,092 |
| Incoming citations | 100 | 42,602 | 5.71 | 3.44 | 1,092 |
| Path evidence rows plus 100 reviews | 101 | 164,995 | 75.29 | 5.17 | 1,092 |
| Unresolved citations | 100 | 41,244 | 36.52 | 4.44 | 1,092 |
| Export | 704 | 363,436 | 13.90 | 8.91 | 1,092 |
| Full import into fresh peer | 704 | 17 | 48.28 | 7.91 | 1,088 |
| Rebuild status | 1 | 14 | 52.09 | 7.52 | 1,088 |
| Integrity check, events verified | 704 | 99 | 35.80 | 6.69 | 1,088 |
| Concurrent export 1 | 704 | 363,436 | 14.49 | 8.89 | 1,164 |
| Concurrent export 2 | 704 | 363,436 | 18.41 | 8.95 | 1,164 |
| Concurrent insertions | 100 | 17 | 8.27 | 3.67 | 1,164 |

The three commands overlapped by 6.2–9.0 ms. All six readers saw the complete earlier packet. The final export in every run contained 804 events. Timing includes process startup and stdout to a local file. Generation, store initialization and Python result checks are outside the timed region. RSS comes from `wait4` per CLI invocation and does not measure the combined process tree. Store size sums file lengths after each operation or concurrent group. Temporary peaks during writes are unmeasured.

The median combined export and peer import took 62.18 ms, excluding transport. A duplicate delivery still spent 11.39 ms processing the packet. The path query also runs Git and produces a larger response than a lookup of incoming citations. This sample cannot isolate Git cost or predict large deployments. Compare full replay and query costs with an application's actual recovery and interaction budgets before choosing an optimization. There is no timing gate in CI.

| Input | SHA-256 |
|---|---|
| Canonical initial packet | `90e19b775d2fb3d9089a07af3bd653fd28d8ecd06a3f8774f0b9f66a45a6c8f9` |
| [Source manifest](../tools/measure_workload.py) of Rust sources, Cargo manifests, lockfile and toolchain | `adfd59c8b235842b60b1d580e6ed8887f367cb73315713001f49745b63777d1a` |
| Local executable | `6731fc13b74dd70466b4d6ec6c2af4c551cb93e9f55e46dccb9958149c4e2d0b` |
