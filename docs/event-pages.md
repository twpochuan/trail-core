# Read a retained event set

An agent can pause after one question and finish that same result after a correction. `event cut` retains the set of all committed events in one local authority. `event page` reads it without keeping a database transaction alive between requests. Both require ordinary access to that store. A cut or cursor grants no permissions. Check access again before resuming. An application with narrower access rules must enforce them outside this whole-store interface.

## Finish a read after another commit

Run from the repository root after `cargo build --locked`. The following shell example uses jq and a disposable store.

```sh
set -eu
demo=$(mktemp -d)
trail() { target/debug/trail --store "$demo/db" "$@"; }
trail init
trail event import fixtures/history-reads/initial.json
trail event cut > "$demo/a"
jq '{op:"page",cut:.cut,query:{kind:"example/question"},after:null,limit:1,max_bytes:2048}' \
  "$demo/a" > "$demo/request"
trail event page "$demo/request" > "$demo/first"
jq -e '.next != null and (.items | length) == 1' "$demo/first"
trail event import fixtures/history-reads/correction.json
trail event cut > "$demo/b"
jq --slurpfile first "$demo/first" '.after=$first[0].next' "$demo/request" > "$demo/resume"
trail event page "$demo/resume" > "$demo/last"
jq -e '.next == null and (.items | length) == 1' "$demo/last"
```

The first and last pages cover the two original questions. Only a new read at B can include the third question and the correction. Read the [reference answers](../fixtures/history-reads/expected.json) for the exact IDs. To open the source from the first answer at A, continue in the same shell.

```sh
jq --slurpfile first "$demo/first" '.query={exact:$first[0].items[0].body.edges[0].to}' \
  "$demo/request" > "$demo/detail"
trail event page "$demo/detail" | jq -e '.items[0] | .current and .body.text=="8 of 10 trials succeeded."'
```

## Request and response

The Rust entry points are `Store::event_cut()` and `Store::event_page(request_bytes)`. Each returns a JSON value on success. The CLI accepts a file or `-` for standard input. Capturing returns `{"cut":"…","events":3}`. Use the complete opaque string in the page request.

Supply exactly `op` (`"page"`), `cut`, `query`, `after`, `limit` and `max_bytes`. Start with `after:null`. Each response has the same `cut`, an array of `items` and a `next` string or null. Continue with that string in `after` and the original cut and query. The two positive integer limits can change. Discard partial output on an error. A null `next` means the read is complete. An empty array with null `next` means no matches remain.

Each item contains `revision_id`, the complete `body` and a boolean `current`. It is current if no child of the revision belongs to this cut. A fork can have multiple current revisions. Superseded revisions remain readable. A current revision need not be adopted by any ref. Use the full object key and revision ID for lookups.

| Query | Rows at the specified cut | Order |
|---|---|---|
| `"all"` | All revisions | First capture, then digest within that group |
| `{"kind":"example/question"}` | Every revision of that kind | Same as all |
| `{"object":KEY}` | All revisions of the object, including superseded heads | Digest |
| `{"exact":PIN}` | Zero or one revision | Single result |
| `{"incoming":PIN}` | Each source revision with an edge to that pin, once | Source digest |

Replace KEY with `{"origin_store_id":…,"object_ulid":…}` and PIN with that key plus `revision_id`. For incoming results, inspect all matching edges on each returned body to recover their verbs. An absent destination can still have incoming edges. An empty exact lookup at a valid cut leaves that pin unresolved at that cut, even after it arrives later. Neither a digest nor a traversal position describes arrival time.

`limit` bounds item count. `max_bytes` bounds the compact UTF-8 response, including metadata, punctuation and the CLI's final LF. An item is indivisible. A successful nonfinal page always contains at least one item. The decoder applies the [control request profile](m1-contract.md) including unique member names and safe integers.

| Failure | Next action |
|---|---|
| `page_too_small` | Increase the byte budget for the same request. Even an empty envelope needs space. |
| `invalid_request` | Check fields, types, coordinates and limits. |
| `invalid_cursor` | Restart the original query. A cursor binds its position, ordering, cut and query. |
| `cut_unavailable` | Recover the retained store or discard partial results and start a fresh baseline. The missing interval remains unknown. |
| `damaged_history`, database or I/O errors | Stop. Follow the [recovery procedure](recovery.md) before relying on the history. |

## Storage and trust

The first capture creates two optional tables inside one immediate SQLite transaction. It retains one ordinal and revision ID per captured event and one boundary and digest per distinct cut. New IDs are sorted within each capture. A repeat without additions returns the same cut. The digest binds the authority, previous cut, boundary and ordered additions. Restored copies can read common cuts. A divergent continuation with the same authority and event count cannot substitute for the original. A checksum detects accidental mix-ups. It provides no authentication.

There is no change to event ingestion, exchange packets, journal mode or schema version 1. A capture scans the event IDs while holding the writer lock. Pages check their boundary and resume key. An unfiltered read checks for skipped positions as it goes. Filtered reads visit matching records and rely on intact membership and indexes. Use `store check` for full verification. Type filters can visit the whole history. The byte limit is an output guarantee. It sets no bound on SQLite work or process memory. There is no automatic expiry or pruning.

A verified backup preserves retained cuts. An event export omits them. `store check` replays the cut digests and `store rebuild` preserves those records. Ordinary pages assume an intact store, as do ordinary exports. An undetectable loss of the entire optional history requires external evidence such as a saved token or verified backup. Keep independent records for refs, receipts, access, delivery and any intermediate state that must survive between captures. See [M3 history coverage](m3-history-reads.md#history-coverage).

Run `python3 -B tests/event_pages.py --bin target/debug/trail` to check the example, exact byte budgets, missing targets, merged forks, rebuilds, divergent restores and damaged membership.
