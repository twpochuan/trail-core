# When is it cheaper to catch up?

For a private replica with 20,001 events, finding and applying two additions took 26 ms here. A fresh export and replay took 1.46 s. With only 81 events and 21 additions, a fresh replay was faster even with all additions on one page. Choose based on update size, per-page overhead, the cost of keeping a baseline and the consumer's recovery budget.

## Repeat the comparison

Use the [local workload setup](workload.md) on macOS or Linux. The [measurement script](../tools/measure_pages.py) uses the [same generator](workload.md#many-agents-sharing-evidence) as the concurrent exercise. Each agent has an individual note and a plan. By default all 1,000 plans cite a shared notice. One atomic update corrects the notice and revises one plan. Each CLI call starts a new process. No other process writes to the measured stores.

```sh
cargo build --release --locked --offline
python3 -B tools/measure_pages.py
python3 -B tools/measure_pages.py --agents 100
python3 -B tools/measure_pages.py --agents 10000
python3 -B tools/measure_pages.py --updates 100
python3 -B tools/measure_pages.py --updates 100 --depth 3
python3 -B tools/measure_pages.py --shared 250 --updates 100
python3 -B tools/measure_pages.py --shared 0
python3 -B tools/measure_pages.py --agents 40 --shared 20 --updates 20
python3 -B tools/measure_pages.py --agents 40 --shared 20 --updates 20 --limit 1
python3 -B tools/measure_pages.py --agents 50 --depth 4 --updates 4 --max-bytes 1200
```

The tool checks the generated events against the full export, the exact ordered additions against the staged packet, and both replicas against the export. Retrying the update must insert zero. It also checks the old notice at both cuts, the first page of incoming links at A, a missing kind, a verified backup and restore, and an index rebuild. It stops on any failed command or assertion. Keep the JSON to inspect individual operations, process memory and file sizes.

## End-to-end costs

Rust sources as merged in `375fadf`, release build, Rust 1.100.1, macOS 15.6.1 arm64, Python 3.12.13. Four fresh WAL trials per command. Discard the first and report medians of three in milliseconds. Local load and cache state varied. These observations set no CI threshold or deployment capacity.

- **Catch-up** starts from the applied A replica and a completed source write. Time includes capturing B, reading the saved checkpoint, saving the pending endpoint, requesting all [change pages](event-pages.md#catch-up-after-a-completed-read), decoding, staging, importing the complete interval and replacing the checkpoint locally. The default limits are 32 items and 32,768 bytes per page. Response bytes sum page stdout including metadata and line endings.
- **Full replay** runs second on the same quiescent source. Time includes exporting the entire history to a local file and importing it into an initialized empty store. This path needs no page decoding and saves no checkpoint. Export bytes include the final line ending.
- Both exclude initial setup, generating inputs, the source write, network transport and subsequent verification. A checkpoint file replacement provides no power-loss guarantee. A real remote client also pays for request traffic and round trips.

| Shape | Events at A | Added | Pages | Response bytes | Export bytes | Catch-up ms | Full replay ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Default | 2,001 | 2 | 1 | 1,436 | 1,160,500 | 17.71 | 150.88 |
| 100 agents | 201 | 2 | 1 | 1,435 | 117,397 | 16.56 | 20.64 |
| 10,000 agents | 20,001 | 2 | 1 | 1,437 | 11,609,503 | 26.45 | 1,455.72 |
| 100 plans revised | 2,001 | 101 | 4 | 88,955 | 1,246,027 | 58.19 | 140.81 |
| Same update, depth 3 | 4,001 | 101 | 4 | 88,955 | 2,973,813 | 77.03 | 367.51 |
| 250 sharing, 100 revised | 2,001 | 101 | 4 | 88,921 | 1,086,993 | 52.86 | 140.78 |
| No shared citations | 2,001 | 1 | 1 | 556 | 947,635 | 19.27 | 103.14 |
| 40 agents, 20 revised | 81 | 21 | 1 | 18,107 | 60,122 | 18.31 | 15.60 |
| Same update, one item per page | 81 | 21 | 21 | 21,449 | 60,122 | 116.92 | 15.60 |
| 50 agents, depth 4, 1,200-byte limit | 251 | 5 | 5 | 4,740 | 191,556 | 38.18 | 27.79 |

With 100 revised plans at depth 1, the source write took 22.60 ms. Capturing B took 8.55 ms. The four page commands took 21.69 ms in total. Applying the staged 86,874 bytes took 22.84 ms, saving and replacing the checkpoint took 0.43 ms and a later duplicate import took 6.68 ms. Each figure is a separate median. The end-to-end timer also includes Python work and file I/O between commands.

## How much work does a bounded response require?

| Agents | Capture A ms | Repeat A ms | Capture B ms | First page ms | Exact ms | Incoming ms | Missing kind ms | Source KiB before / after A |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 5.88 | 4.72 | 5.11 | 5.15 | 4.92 | 5.04 | 4.67 | 384 / 432 |
| 1,000 | 12.17 | 5.84 | 5.95 | 5.22 | 5.66 | 5.42 | 6.46 | 3,532 / 3,884 |
| 10,000 | 64.03 | 11.87 | 11.37 | 6.90 | 6.41 | 6.67 | 33.42 | 35,604 / 38,976 |

These three histories share the notice and revise one plan. The first page and first incoming page at A each returned 32 rows. Incoming matches total 100, 1,000 and 10,000 respectively. A missing kind returned zero rows each time but can scan the whole history. Every capture scans IDs under the writer lock, even with no additions. Disk sums source file lengths after process exit in the first measured trial.

For 10,000 agents, the largest individual CLI peak RSS during capture B, page delivery or apply was 5.14 MiB. Full export or import reached 185.17 MiB. Median time and peak RSS were 609 ms / 73.36 MiB for a full check, 765 ms / 77.42 MiB for verified backup, 802 ms / 73.94 MiB for restore and 1,582 ms / 73.38 MiB for an index rebuild. RSS uses `wait4` over the three measured trials. It excludes Python and concurrent processes. The consumer holds the entire interval in memory. Output limits alone cannot bound application memory or maintenance work.

## Should exact reads be batched?

A separate local Rust experiment with the production sources at `6d61f13` compared repeated `Store::get` calls on one open store, a cached SQLite statement per coordinate and one prepared statement reused inside a single read transaction. All fetched canonical bodies using the complete key and revision ID. The last two paths were temporary prototypes. They omit a public API's error and size policies.

The store held E1 from the [initial packet](../fixtures/history-reads/initial.json) and 100,000 copies of Q3 from the [correction packet](../fixtures/history-reads/correction.json), each with a distinct object ULID from 1 through 100,000 in 26 zero-padded decimal digits. The first N pins in digest order each returned a 286-byte body. Rotate the three modes each round, discard three rounds and take the median of 101 more. Compare every output byte and reject a pin with a different object key. The times below are **microseconds per group** on the same local platform and toolchain, excluding process startup.

| Pins | Repeated get | Cached per pin | Single transaction |
|---:|---:|---:|---:|
| 1 | 4.21 | 2.33 | 2.83 |
| 8 | 31.21 | 17.46 | 7.42 |
| 64 | 252.71 | 142.17 | 48.75 |
| 512 | 2,157.00 | 2,039.50 | 1,168.54 |

Keep the single-pin interface for now. The transaction saved about 0.20 ms for 64 small cached reads. A consumer with measured lookup pressure should specify its group size, missing-item behavior, shared snapshot needs and byte limits before committing to a public batch contract. This experiment says little about starting a separate CLI process per item or reading larger bodies.
