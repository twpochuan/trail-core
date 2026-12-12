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

Record the resolved binding and comparison commits explicitly. The CLI defaults both selectors to `HEAD` and this reader defaults the binding to the comparison commit. When a decision has newer revisions, `brief check --coordinate` reports current heads. Use `event incoming ORIGIN ULID --rev ID` to find reviews of the exact earlier decision.

The packet omits local refs, receipts and application policy. If the question concerns which revision a team adopted, retain that decision and its policy inputs separately. To restore the store's own authority, use a [complete backup](../README.md#keep-local-history-safe). The [M2.5 plan](m2-5-hardening-plan.md) describes additional checks for these different uses.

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
