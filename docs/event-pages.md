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

The first and last pages cover the two original questions. A new read at B can include the third question and the correction. Read the [reference answers](../fixtures/history-reads/expected.json) for the exact IDs. To open the source from the first answer at A, continue in the same shell.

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
| `{"since":A}` | All revisions added after retained cut A through the request cut | Same as all |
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
| `invalid_interval` | The starting cut follows the requested upper cut. Check the saved pair. |
| `invalid_cursor` | Restart the original query. A cursor binds its position, ordering, cut and query. |
| `cut_unavailable` | Recover the retained store or discard partial results and start a fresh baseline. The missing interval remains unknown. |
| `damaged_history`, database or I/O errors | Stop. Follow the [recovery procedure](recovery.md) before relying on the history. |

## Catch up after a completed read

Use `{"since":A}` as the query and B as the request cut, substituting the saved token strings. This selects the new revisions in **(A, B]**. Both cuts must exist on the same retained history. Equal cuts yield an empty result. Later writes, including new children, leave every page and its head flags at B. This operation covers the entire event set. A filtered page cannot establish that a replica has all prerequisites.

A cursor marks the next page to receive. An applied checkpoint says which complete event set the consumer has published. Keep them separate. For a small private replica, keep the pending endpoints A and B on disk before attempting the import. Read all pages into staging, keep each supplied ID and body, then import one `trail-core/packet/1`. The importer verifies IDs, orders parents before children and commits all or none. Only then save B as applied. A child can sort before its parent on a different page. Never publish a partial interval.

Continue the example above. Here the initial packet is the complete A baseline. In general obtain that baseline by staging `"all"` at A. The following loop uses Python 3 and trusts the local CLI and private files. It demonstrates a lost acknowledgement by applying the complete packet twice before saving the new position.

```sh
target/debug/trail --store "$demo/replica" init
target/debug/trail --store "$demo/replica" event import fixtures/history-reads/initial.json
cp "$demo/a" "$demo/applied"
python3 - "$demo" <<'PY'
import json, subprocess, sys
from pathlib import Path
root = Path(sys.argv[1])
before = json.loads((root / "applied").read_bytes())
after = json.loads((root / "b").read_bytes())
req = dict(op="page", cut=after["cut"], query={"since": before["cut"]},
           after=None, limit=1, max_bytes=2048)
events = []
while True:
    cmd = ["target/debug/trail", "--store", root / "db", "event", "page", "-"]
    page = json.loads(subprocess.check_output(cmd, input=json.dumps(req).encode()))
    if page["cut"] != after["cut"]:
        raise ValueError("Unexpected cut")
    events.extend(dict(revision_id=e["revision_id"], body=e["body"]) for e in page["items"])
    req["after"] = page["next"]
    if req["after"] is None:
        break
if len(events) != after["events"] - before["events"]:
    raise ValueError("Incomplete interval")
(root / "batch").write_bytes(json.dumps(dict(format="trail-core/packet/1", events=events)).encode())
PY
target/debug/trail --store "$demo/replica" event import "$demo/batch"
target/debug/trail --store "$demo/replica" event import "$demo/batch"
cp "$demo/b" "$demo/next"
mv "$demo/next" "$demo/applied"
target/debug/trail --store "$demo/replica" event export > "$demo/result"
trail event export > "$demo/reference"
cmp "$demo/result" "$demo/reference"
```

The first import inserts two events. The second inserts zero. The comparison works because the example source stops at B. If it has already advanced, compare against a full read at B. A changed revision can make an older head historical without resending that older event. A new target can also resolve old links. Recompute affected results from the event graph, or rebuild if uncertain.

This consumer serializes updates to one private replica. On interruption before import, discard staging and request the interval again. On an uncertain import result, retry **the same (A, B]** before advancing. The example retains B in `$demo/b`. If B was lost, rebuild a fresh replica. Another branch can still recognize A. Applying its changes to a replica that may already contain B can silently mix two histories. Keep the replica and its checkpoint together across restores. If they disagree, a token is unavailable, or the history diverged, discard partial work and populate a fresh replica from a new baseline. Record any lost coverage as unknown. A packet cannot remove unrelated events from an old replica. The example holds the full interval in memory and uses file replacement for ordinary restarts. Power-loss durability, concurrent consumers and atomic publication of external side effects require application-specific handling.

## Storage and trust

The first capture creates two optional tables inside one immediate SQLite transaction. It retains one ordinal and revision ID per captured event and one boundary and digest per distinct cut. New IDs are sorted within each capture. A repeat without additions returns the same cut. If a capture reply is lost and a new event arrives before retry, the retry can return a later cut. Keep the last confirmed token. Use the newly returned cut as an explicit new endpoint. The digest binds the authority, previous cut, boundary and ordered additions. Restored copies can read common cuts. A divergent continuation with the same authority and event count cannot substitute for the original. A checksum detects accidental mix-ups. It provides no authentication.

There is no change to event ingestion, exchange packets, journal mode or schema version 1. A capture scans the event IDs while holding the writer lock. Pages check their boundary and resume key. An unfiltered read checks for skipped positions as it goes. Filtered reads visit matching records and rely on intact membership and indexes. Use `store check` for full verification. Type filters can visit the whole history. The byte limit is an output guarantee. It sets no bound on SQLite work or process memory. There is no automatic expiry or pruning. Compare the [local costs of capture, paging and full replay](catch-up-cost.md) before choosing a recovery strategy.

A verified backup preserves retained cuts. Older schema-1 binaries can copy these optional tables without validating them. Use a cut-aware reader to check the restored history before resuming. An event export omits them. `store check` replays the cut digests and `store rebuild` preserves those records. Ordinary pages assume an intact store, as do ordinary exports. Losing the whole optional history or rolling back to a consistent earlier prefix can pass local checks. Detect that loss with an independently saved token or verified backup. Keep independent records for refs, receipts, access, delivery and any intermediate state that must survive between captures. See [M3 history coverage](m3-history-reads.md#history-coverage).

Run `python3 -B tests/event_pages.py --bin target/debug/trail` to check the example, exact byte budgets, missing targets, merged forks, rebuilds, divergent restores and damaged membership. Run `python3 -B tests/event_changes.py --bin target/debug/trail` for split deliveries, interruption, retry and recovery from a gap.
