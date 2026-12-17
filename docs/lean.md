# Local model audit

The [Lean model](../proofs/TreeAdmission.lean) describes one atomic publication step and the records visible after successful imports. It gives conditions under which an implementation should agree with the [conformance cases](conformance.md). The proofs cover definitions in Lean. The CLI and store checks exercise Rust, SQLite and actual concurrent processes separately.

With the [pinned Lean toolchain](../lean-toolchain) already installed, run the offline audit from the checkout root.

```sh
python3 tools/proof_audit.py --lean "$HOME/.elan/bin/lean"
```

The [auditor](../tools/proof_audit.py) compiles with warnings as errors, checks the dependencies of 14 named theorems and verifies that a planted axiom fails the audit. It allows `propext`, `Classical.choice` and `Quot.sound`. The product and hosted tests run independently of Lean.

## Local authority

Natural numbers label identifiers. A coordinate retains both parts of the object key and the revision digest. A request ID pairs the caller and its token across all ref keys of a single authority. Assume well-formed requests, serialized steps, exact target availability and durable retention of accepted receipts. An absent target clears the ref. A fresh advance requires room below the wire limit. The model makes no assertion about process scheduling, authentication or recovery of lost receipts. [Read-only inspection](recovery.md#inspect-a-lost-cas-reply) is exercised separately against SQLite.

| Theorem | Production operation | A mismatch would be visible in |
|---|---|---|
| `stale_rejected` | [Ref CAS](../crates/trail-store/src/refs.rs) compares a fresh request with the current generation | The stale request in [the CAS trace](../fixtures/event-2-draft/cas/trace.json) |
| `two_from_same_generation` | A second fresh writer cannot publish from the previous generation after the first succeeds | The two-process race in [check_cas](../tests/store_exchange.py) |
| `replay_preserves_authority` | A matching receipt answers a retry even after the ref moves | Reopening before replaying B in the trace, and [adoption after import](../tests/real_handoff.py) |
| `changed_intent_rejected` | Ref CAS rejects reuse of a caller and request ID with a different key, expected generation or target | Request A sent to another key in the trace |
| `clear_reclaim_and_replay` | Two distinct fresh requests clear and then reclaim, advancing twice. Replaying the clear leaves the entire later authority intact. | The B, C, B sequence with the generation-3 checkpoint in the trace |

## History and pins

A history is a set of decoded records. Each record names its complete canonical body, coordinate, parent coordinates and pinned destinations. Assume independently validated bodies and ancestry rules, including acyclicity and the merge antichain. Compatible records agree on every shared digest and on the creation for each object. Every parent must be available locally or in the incoming batch. A citation may remain unresolved. These conditions do not establish delivery time, reader access or adoption.

| Theorem | Production operation | A mismatch would be visible in |
|---|---|---|
| `compatible_union` | [Packet admission](../crates/trail-store/src/events.rs) preserves parent availability and agreement for compatible records | The split batches in [three-store replay](../tests/exchange_histories.py) and rejected creation or missing parent in [check_packet](../tests/store_exchange.py) |
| `exchange_order_and_retry` | Once deliveries succeed in both orders, exchanging two batches and retrying one leaves the same event set | Reordering, forwarding and duplicate transfer in three-store replay |
| `exact_pins_preserved` | [Exact revision reads](../crates/trail-store/src/events.rs) and [brief lookups](../crates/trail-store/src/queries.rs) retain the destinations on the old revision | A later source head drops the anchor while the merged decision still cites its historical revision in three-store replay |
| `heads_form_antichain` | The [merge check](../crates/trail-store/src/events.rs) skips the walk when no stored child lists a candidate as a parent | [Pairs and triples](../crates/trail-store/src/tests/merges.rs) include current and historical parents |

For the last theorem a strict ancestor path contains at least one edge. Every candidate must have no child in the same snapshot. The proof uses just the first edge, without assuming a single parent or acyclicity. It does not show that the SQLite index is complete, that the lookup uses the right transaction or that a historical parent makes a merge invalid. The implementation checks ancestry when any candidate has a child.

The order theorem is a set identity. A batch that needs a parent supplied only by another batch can fail when delivered first. The theorem presupposes successful admissions and cannot authorize that reordering.

## Earlier single-parent model

`ranked_acyclic` uses a decreasing rank along each parent edge. `published_or_unchanged_is_acyclic` assumes both the old and proposed snapshots already pass validation. The related production checks are packet ordering and parent validation in [events.rs](../crates/trail-store/src/events.rs), exercised by `packet_order_rejects_cycles_and_conflicting_verified_bytes` and [rejected packet replay](../tests/store_exchange.py).

`left_only_safe`, `right_only_safe` and `independent_publications_can_cycle` form one counterexample. Each isolated edge is safe, yet together the edges form a cycle. The packet-order test checks this two-edge rejection. The single-parent examples describe a possible application policy. They do not prove admission of a multi-parent revision DAG or require the ref store to impose a tree policy.
