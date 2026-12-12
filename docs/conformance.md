# Compatibility and replay cases

Use the [M1 contract](m1-contract.md) to implement a reader or writer. The [fixture directory](../fixtures/event-2-draft) supplies the inputs and expected results without a Rust dependency. The [recorded handoff](git-handoff.md) covers real Git objects. The S1 pin in the paper example is illustrative.

## Read and write matrix

| Layer | Read | Write |
|---|---|---|
| Event body | `trail-core/event/2-draft` at its original coordinate | The same tag and canonical bytes, including unfamiliar annotations and supported extensions |
| Exchange envelope | `trail-core/packet/1`, with independently checked body IDs | The same tag, one record per revision in digest order. Local refs and receipts stay with the issuing authority. |
| SQLite | Current schema 1. Opening a recognized [unversioned WP-01 store](../fixtures/wp-01.sql) migrates it to 1. | Schema 1 only. The CLI cannot write a WP-01 database. |
| Native package | [Verify the manifest and archive](native-candidate.md) for the selected source commit and host. | The package version follows release selection independently of the wire and SQLite versions. |

The event tag participates in its digest. Reject other event or packet tags with `unsupported_event_format` or `unsupported_packet_format`. An unknown store schema returns `unsupported_store_schema`. A future encoding needs its own examples and explicit support before a writer can use it.

## Reproduce the bytes

Read S1, D1, R1 and R2 in order from [valid](../fixtures/event-2-draft/valid). For each JSON input compare the canonical UTF-8 bytes with its `.jcs` file and the SHA-256 ID with [ids.json](../fixtures/event-2-draft/valid/ids.json). Exclude the final LF added by the CLI for display. The independent Python reader checks these bytes against the examples in the contract. It checks the lexical profile here, while the store enforces the full admission rules.

Each name in [invalid/expected.json](../fixtures/event-2-draft/invalid/expected.json) points to a complete file in that directory. Feed its bytes directly into the event decoder and compare the error code. Parsing and serializing the input first can lose duplicate names or number spellings. One file contains a malformed UTF-8 byte.

## Replay local CAS

Use [cas/trace.json](../fixtures/event-2-draft/cas/trace.json) with a fresh authority. Load the listed `events` from `valid` and compare the named ref with `initial`. Apply `steps` in order, reopening the authority between calls. Compare each `reply` and any explicit `state` checkpoint. Replaying the clear returns its generation-2 receipt while the ref stays at generation 3. A fresh rejected request can reuse its ID.

At `before_race`, send both `race.requests` concurrently. Preserve request order in the reply array regardless of completion order. The replies and observed final ref must jointly match one entry in `race.outcomes`. Retry the winning request after reopening. Its original reply and the final ref must both remain unchanged.

## Run locally

The first two commands use Python alone. The exchange generator emits one packet, delivery batches and expected observations for an independent implementation. The CLI runs use disposable stores. Git comparisons require full history and Git with `--no-lazy-fetch`.

```sh
python3 -B tests/wire_fixtures.py
python3 -B tests/exchange_histories.py --emit
cargo build --locked
python3 -B tests/wire_fixtures.py --bin target/debug/trail
python3 -B tests/store_exchange.py --bin target/debug/trail --group all
python3 -B tests/exchange_histories.py --bin target/debug/trail --git git
```

The packet group checks atomic rejection of a valid new event mixed with a bad digest, conflicting creation or missing parent. The three-store replay checks reordered and split delivery, duplicate transfers, a fork and merge, an ambiguous alias and a citation resolved only by its exact target. It compares exports, heads, incoming edges, alias matches and brief reports before and after rebuilding indexes. Equal exports do not establish when evidence reached each store.
