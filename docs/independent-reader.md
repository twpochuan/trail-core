# Reconstruct a handoff from its public inputs

A receiving reader can inspect the exact decision, its object's current heads, the reviews targeting each head, one hop of pinned evidence, and the bytes of the original passages. Supply these inputs from the same handoff.

| Input | Contents |
|---|---|
| Packet | An accepted ancestry-complete `trail-core/packet/1` export captured at the desired cut. |
| Coordinate | A JSON object with `origin_store_id`, `object_ulid` and `revision_id` for the shared decision. |
| Git repository and ID | A local Git object database and its declared lowercase UUID. If the binding commit has a regular tracked `.trail/repo-id`, its contents must agree. When the file is verifiably absent, the supplied UUID is the custodian's explicit binding. |
| Comparison commit | The full immutable Git commit ID to compare against the evidence pins. The optional binding commit defaults to the comparison commit. |
| Git executable | A Git version that accepts `--no-lazy-fetch`. Object reads also disable replacement objects. |

## Capture the inputs

The event packet fixes the visible history. The comparison commit fixes the Git tree. For example, a review that arrives tomorrow can target today's decision without changing either the decision ID or the comparison commit.

`trail event export` includes the entire store's event history. Use a store whose full history is permitted for the recipient. Export first, then import that packet into a fresh store and run the production checks there without other writers. Give the independent reader the same packet. Exporting a live store after reading it can include intervening writes.

Record the resolved binding and comparison commits explicitly. The CLI defaults both selectors to `HEAD` and this reader defaults the binding to the comparison commit. Retain the commits, trees and pinned blobs in an authorized archive or repository with a retention policy. The packet records the pins while Git supplies the file bytes. Check that the recipient can reopen the passages before retiring the source.

Keep the packet, coordinate, repository ID, commit IDs and observed output together. The [recorded handoff](git-handoff.md) shows an example. A capture covers only that observation. For historical reads between captures, a deployment would need a known starting state and an authority-local log of atomic admissions, ref changes and policy changes. Mark any period with missing entries as unknown. Revision hashes, ULID timestamps and ref generations cannot recover arrival order.

## Keep adoption separate

Suppose D1 cites S1 and a reviewer verifies D1. D2 then replaces D1 and drops the citation. The application sees D2, deliberately adopts D1 and immediately captures the packet. Two questions about this same capture have different answers.

| Question | How to answer |
|---|---|
| What was current at capture time? | Replay the packet and run `brief check --coordinate` with D1. The report shows D2 as the sole head with empty reviews, evidence and unresolved citations. The independent reader returns D1's exact body in `decision`, the same head report and an empty `passages` array. |
| What supported the adopted revision? | Keep the accepted CAS receipt and confirm its D1 target with `ref get KEY` at capture time. In the captured history, use `event get ORIGIN ULID --rev ID` for D1 and `event incoming ORIGIN ULID --rev ID` for reviews targeting D1. Read the review at its source coordinate. Follow D1's exact `cites` coordinate to read S1 with `event get ORIGIN ULID --rev ID`. Pass its `core/anchors` entry to `brief open` to recover the original bytes. |

For a decision audit, retain the adopting authority, visibility scope, authorized exact coordinates, policy version and inputs, ref request and accepted receipt alongside that capture. Coordinate these records with the application writer so they describe the same decision. An event export omits refs, receipts and policy. Use a [complete backup](../README.md#keep-local-history-safe) for authority recovery.

Before admitting external submissions, authenticate the submitter separately from the event's actor field. Check permission to revise each object and validate the packet in isolation. Restrict access to the authoritative store and its ref writer. The application must authorize each adoption independently. The CLI assumes a trusted caller with filesystem access.

Before handling restricted material, identify every permitted revision and recipient, including access to Git history. Separate stores and credentials by scope. Apply the same restrictions to backups, reports, logs and exports. A private store can cite a public coordinate while the public store stays unchanged. Exporting the private store would reveal the link. Keep originals subject to deletion in controlled storage outside immutable history.

## Replay and compare

Run the Python standard-library reader from an ordinary source checkout.

```sh
python3 tools/read_handoff.py --packet packet.json --coordinate decision.json \
  --repo ./repository --repo-id "$REPO_ID" --binding "$BINDING_COMMIT" \
  --at "$COMMIT" --git "$GIT" > reconstructed.json
```

The reader recomputes canonical event digests, derives heads from parent links and joins edges by all three coordinate fields. It reads immutable Git trees with `ls-tree -z` and opens the pinned blobs directly. It expects previously admitted events and complete ancestry. Event admission and ref arbitration belong to the writing authority.

The output contains `decision` with the exact shared coordinate and complete event body, `report` with `heads`, `reviews`, `evidence` and `unresolved`, and a `passages` array. Each passage identifies the reporting head, evidence coordinate, logical target and pin. Its `bytes_hex` field preserves every byte, including CR, LF and a final unterminated line. If the historical pin cannot be opened, the passage carries its `error` code instead. Reviews retain the author's type and ID, stance, exact target and text.

To compare a production reading, run `event get` on the shared coordinate, collect `brief check --coordinate` at the same immutable commit, and run `brief open` on each returned anchor. Save the observed decision, report and passage results in the same envelope. After both readers finish, run the comparison.

```sh
python3 tests/handoff_compare.py --observed observed.json --reconstructed reconstructed.json
```

The comparison accepts different orderings of the result rows. It checks all fields, duplicate row counts, historical passage bytes and the original ordering inside each event body.

## Reproduce the checks

Run the [handoff command](git-handoff.md#replay) with full Git history. The [test](../tests/real_handoff.py) captures two views of the recorded decision at identical Git commits. Only one receiver initially sees the review. Once both exports agree, the independent reader reconstructs the distinct earlier reports and the same historical passage bytes.

The test then adds synthetic submissions. Two receivers explicitly adopt different revisions of the same decision under the same local ref name. A sender removes the citation, endorses its own revision and updates its own ref. Both receivers see the new head after import. Each retains its own adopted coordinate, citation and replayable receipt. A synthetic private review leaves the public export byte-for-byte unchanged. These checks exercise separate stores on one machine. The [X5 disclosure case](cross-application.md#seven-cross-application-conformance-cases) still requires two configured trust domains.
