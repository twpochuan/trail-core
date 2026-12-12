# Two proposals, one clean Git merge

In this [M2.5 experiment](m2-5-hardening-plan.md#git-exchange-experiment), two contributors independently revise one approved decision. Each adds a separate file. Git can merge the files cleanly while trail still reports two competing heads. The custodian keeps the original decision until a separate adoption.

## Run the exchange

Use a Git executable that accepts `--no-lazy-fetch`. From the project root run

```sh
cargo build --locked
python3 -B tests/git_exchange.py --bin target/debug/trail --git git
```

The [walkthrough](../tests/git_exchange.py) uses a temporary Git repository, separate SQLite stores and synthetic actors. It needs no remote. Its file convention and branch names are local to the experiment.

## Submit a change

The custodian retains an approved decision, its source and its exact review as an ancestry-complete `base.json`. The custodian also keeps the adopted coordinate and local ref receipt outside the submitted files. Both contributors receive the permitted base packet, decision coordinate, source coordinate and Git history including the original guide.

Each contributor starts a branch at that same Git commit, initializes a separate store outside the checkout and imports the base with `trail --store "$STORE" event import base.json`. They submit a complete replacement using `trail --store "$STORE" brief decide proposal.json`. The request contains the contributor's `actor`, the replacement `text`, the approved coordinate in `parent` and the exact source coordinates to retain in `cites`.

- The `keep` branch retains the original citation.
- The `drop` branch sets `cites` to `[]` and changes the guide.

Use the returned coordinate with `event get ORIGIN ULID --rev ID`. Save its canonical JSON output including the final LF as `proposals/<64 lowercase hex digits>.json`. The filename omits the `sha256:` prefix. The digest covers only the canonical event body, excluding the final LF. Commit the proposal and any intended document change. Keep databases, local ref records and unrelated drafts out of the contribution.

## Review the merge

The receiving adapter reads regular proposal blobs directly from the named Git trees. It checks the canonical bytes, filename digest, object key, decision kind and single allowed parent. It builds a `trail-core/packet/1` from those records. Each receiver first imports the trusted base into a fresh store and sets its own adopted ref. Production packet admission validates the proposed revisions against that history.

The experiment compares the merged import with delivery in both branch orders. All three yield the same export and brief. Only the `keep` head carries the citation. Neither inherits the original review. Query `event incoming ORIGIN ULID --rev ID` at the approved decision to find that review. The ref still names that exact decision.

Replay the retained base in isolation against the merged Git commit to check the adopted version. Its evidence reports `file_changed` even though one proposal removed the citation. The [independent reader](independent-reader.md) reconstructs both alternatives and the original passage from the exported packets and Git objects. With the original blob withheld, the tree IDs still establish a change. Both readers report `object_unavailable` when opening the passage.

The experiment assumes permitted inputs. Before accepting outside submissions, authenticate contributors, authorize the changes in scope and restrict the publication authority. Git merging and event validation confer no approval. This case establishes neither incremental synchronization nor cross-machine arbitration.
