# Observed handoff and candidate wire formats

On December 9, 2026, a receiving agent used a fresh local store to inspect a decision about the annotation keys accepted by trail-core. The handoff editor chose to keep existing immutable Draft 2 identities addressable as validation becomes more precise. A second agent reviewed the decision, recomputed four published IDs and recorded a `verifies` edge. Its support covers those four vectors. Both events were authored for this handoff. The two Git revisions predate it.

## What the receiver found

The receiver imported the three events and queried the shared decision coordinate. The first report identified the reviewer, its qualification about other historical inputs, the `file_changed` result and the original pin. The original evidence was line 28 of `docs/m1-contract.md` at commit `4341164`, blob `a8c1aaa`. It said that application keys were namespaced. At commit `dd4ac82`, blob `1d4df26`, the line specifies the grammar for each component of an immediate annotation key and the rule for nested member names.

Before starting the clock, the receiver read the CLI help and the shared coordinate. From immediately before spawning `trail init`, through `trail event import`, to receipt of the full `brief check --coordinate` output took **85.018208 ms** on local macOS arm64. A later exact decision read took **4.641333 ms**. Both numbers measure command execution in one agent session. Human reading, interpretation and time to act were outside the measurement.

The receiver used the README to construct `brief open` input from the returned `target` and `at`. It used `event get --rev` for the decision, cited source and review, then opened the historical passage and used Git to locate the change in the selected file. The handoff supplied the executable, repository, explicit custodian ID, comparison commit, packet and decision coordinate. The file comparison alone would have reported the same status for an edit elsewhere in the file.

## Replay

The receiving client used the default binding HEAD, which was `cc0ebef8` at that instant, and explicitly compared `dd4ac82`. Both full IDs, coordinates, blob IDs, timer boundaries and original passage bytes appear in the [observation](../fixtures/git-handoff/observation.json). The [event packet](../fixtures/git-handoff/events.json) contains the source, decision and review. Starting with the [decision coordinate](../fixtures/git-handoff/decision.json), the independent reader at `cc0ebef8` used the public packet and immutable Git objects. The exact decision, reporting head, cited revision, review author, stance, target, file status and all **318 historical bytes**, including the final LF, matched the live receiving record. The replay repeats both readings into a fresh store and compares them after retrieval.

From this repository with the recorded Git history available, select a Git executable that accepts `--no-lazy-fetch`.

```sh
cargo build --locked
python3 tests/real_handoff.py --bin target/debug/trail --repo . --git git
```

## Wire decision

After the live reading, independent reconstruction and replay agreed, the candidate retained **`trail-core/event/2-draft`** for event reads and writes and **`trail-core/packet/1`** for packet import and export. The S1, D1, R1 and R2 canonical byte strings, SHA-256 IDs and linked references are preserved. Rechecking all four fixtures through a fresh production store reproduced each published ID. The format tags remain part of their respective wire contracts. [Published linked vectors](../fixtures/event-2-draft) · [M1 contract](m1-contract.md)
