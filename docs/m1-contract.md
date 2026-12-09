# M1 protocol contract

Draft 2, December 8, 2026. M1 handoff for production implementation. This contract covers the paper workflow for the first Git client. It fixes the inputs that two readers must interpret identically: event bytes, a Git target and its historical pin, a reviewer's stance, and a conditional update to a named ref.

## Event identity and canonical bytes

An object has the permanent key `(origin_store_id, object_ulid)`. Mint the ULID once and preserve both fields when copying the object. If stores A and B each name an object `notes`, a name lookup can return both keys. An edge always uses the full key and an exact `revision_id`. Conflicting creations for one key are an origin conflict.

The revision ID is `sha256:<lowercase-hex>` over the UTF-8 bytes of the RFC 8785 canonical JSON event body, including its format tag. Carry the revision ID outside those bytes. Validate the input before passing it to a canonicalizer:

- Every decoded JSON member name at every depth, including names inside annotations, must be nonempty and consist entirely of visible ASCII characters (U+0021 through U+007E). Spaces, control characters and DEL are invalid in keys, including when escaped. Compare decoded names and reject duplicates. For example, `"a"` and `"\u0061"` name the same member. JCS orders names lexicographically by unsigned UTF-16 code units. For the allowed names, bytewise ASCII order gives the same order. Escapes in the input contribute no characters to the sort key beyond the character they encode.
- String values may contain any Unicode scalar sequence. Preserve those characters without normalization. Reject invalid Unicode, including unpaired surrogates. Clients can store user-authored text in its original language.
- Validate the **original number token** against the full grammar `0|-?[1-9][0-9]*` and the inclusive range `-9007199254740991` through `9007199254740991`. Reject `-0`, `01`, `+1`, `1.0` and `1e0` before conversion to a host numeric type can erase their spelling.
- Use JCS escaping and retain array order. Parent revision IDs must already be in ascending bytewise order with no duplicates. Deduplicate events only when both ID and canonical bytes match.

JSON input can be indented and its members can arrive in any order. Hash only the canonical output. [RFC 8785, including property sorting](https://www.rfc-editor.org/rfc/rfc8785#section-3.2.3)

## Event bodies, coordinates and edges

The hashed body has exactly eight required members: `format`, `object`, `origin`, `kind`, `parents`, `text`, `edges` and `annotations`. Use `trail-core/event/2-draft` for this wire revision. Every event body is a complete snapshot of the object at that revision. An edge or annotation from the parent persists only if the new snapshot includes it.

| Field | Wire rule |
|---|---|
| `object` | An object with exactly `origin_store_id` and `object_ulid`. The store ID uses lowercase UUID spelling, 8-4-4-4-12 hex digits. The ULID uses exactly 26 uppercase Crockford Base32 characters, begins with `0` through `7` and excludes I, L, O and U. Reject alternate spellings. |
| `origin` | An object with exactly `type` (`human` or `agent`) and `actor_id` (a nonempty string) naming this revision's author. |
| `kind` | A required top-level string of the form `<namespace>/<type>`. Each component matches the full pattern `[a-z][a-z0-9_-]*`. The creation sets the object's domain type. Later revisions retain it. Readers can preserve unfamiliar domain types. |
| `parents` | An array of revision ID strings. Each has the syntax `sha256:` followed by exactly 64 lowercase hex digits. See ancestry rules below. |
| `text`, `annotations` | `text` is a string and may be empty. `annotations` is an object, possibly empty. Immediate annotation names use `<namespace>/<key>`. Each component matches `[a-z][a-z0-9_-]*` in full. Nested member names follow the visible-ASCII rule and all nested values obey the canonical JSON profile. The Git client uses `core/anchors` for an array of anchor records and `brief/alias` for one human-readable alias string. |
| `edges` | An array, possibly empty. The enclosing revision is the source of every edge. The only members are `verb` and `to`, both required. The coordinate in `to` pins the destination. Edge annotations and additional members are invalid in this wire revision. |

### Schema for the edges field

This JSON Schema (2020-12) validates the entire value of `edges`. The coordinate shape also applies to non-null ref targets. Reject repeated `(verb, to)` entries, even if their JSON member order differs. Two distinct verbs may address the same coordinate. Edge array order is retained in the hashed bytes.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "array",
  "uniqueItems": true,
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["verb", "to"],
    "properties": {
      "verb": {"enum": ["cites", "verifies", "contradicts"]},
      "to": {"$ref": "#/$defs/coordinate"}
    }
  },
  "$defs": {
    "coordinate": {
      "type": "object",
      "additionalProperties": false,
      "required": ["origin_store_id", "object_ulid", "revision_id"],
      "properties": {
        "origin_store_id": {"type": "string", "minLength": 36, "maxLength": 36, "pattern": "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},
        "object_ulid": {"type": "string", "minLength": 26, "maxLength": 26, "pattern": "^[0-7][0-9A-HJKMNP-TV-Z]{25}$"},
        "revision_id": {"type": "string", "minLength": 71, "maxLength": 71, "pattern": "^sha256:[0-9a-f]{64}$"}
      }
    }
  }
}
```

### Revision ancestry and redelivery

An empty parent array creates an object. A single parent revises it. Two or more parents merge branches. Every parent must resolve to a revision of the same permanent object with the same `kind`. Resolve ancestry against stored events plus the entire incoming packet, regardless of packet order. Reject missing parents, cross-object parents, cycles and a change of kind. Merge parents form a strict antichain. No listed parent can be a direct or indirect ancestor of another. Parents need not be current heads. A revision may intentionally fork an older revision.

An edge may pin a revision outside the receiving store. Preserve its coordinate when the destination is unavailable. A resolved destination must match all three fields. Local CAS targets have the stricter existence rule below.

After validating the body and recomputing its ID, identical canonical bytes under an existing ID are an idempotent replay, including for a creation. Add no new event or head. Different bytes under one ID are a digest conflict. Two distinct creation events for the same object key are an origin conflict. An invalid packet leaves the receiving state intact.

## Git targets and pins

The repository custodian assigns a UUID once and publishes it as the repository's `repo_id`. Use its lowercase, hyphenated spelling. The default declaration is a tracked `.trail/repo-id` file containing the 36 ASCII bytes of that UUID, followed by end of file, one LF, or one CRLF. Reject a BOM, surrounding whitespace, a lone CR and additional lines. An existing repository can instead distribute the same ID to clients through an explicit custodian-provided binding. Before using a checkout, the client binds it to one declared ID. If declarations disagree or none is available, report an unresolved repository identity. Remote URLs, directory names and root commits do not supply a fallback.

HTTPS and SSH clones with the same declaration address the same logical targets. A fork that carries the declaration also shares those targets. A fork whose custodian wants an independent namespace publishes a new ID for future anchors. Existing pins keep their original repo ID. This ID names a repository lineage. Each deployment establishes access and trust.

The wire form of `target` is a JSON object with exactly three members. Use `scheme: "git-path"`, `repo` for the declared UUID, and `path` for the Git path. Equality uses those three decoded values. The path is a case-sensitive, root-relative Git tree path with nonempty slash-separated components. Reject NUL, absolute paths, and empty, `.` or `..` components. Preserve UTF-8 bytes exactly, without Unicode normalization, percent decoding, or platform separator conversion. For example, `docs/A #1%25.md` includes a space, a literal hash sign and three literal characters `%25`. JSON escaping is the only string escaping at this layer. M1 returns `unsupported_path_encoding` for Git names whose bytes are invalid UTF-8.

The separate `at` object contains `object_format`, `commit` and `blob`. Store full lowercase Git object IDs of the indicated format (40 hex digits for `sha1`, 64 for `sha256`). If supplied, `lines` must be a two-element array of integers satisfying `1 <= first <= last`. The bounds are one-based and inclusive in the pinned blob. A producer pinning lines must ensure the last line exists. Count LF-delimited lines, including a final unterminated line when nonempty. Lines identify the original passage. They do not participate in target equality or relocate automatically. To open the pin, resolve the stored commit and path in the bound repository and verify the regular-file entry has the recorded blob ID.

### Linked event bodies

These four bodies use a paper Git snapshot. The Git object IDs are illustrative. The trail revision ID above each body is the digest of its canonical bytes. S1 and R1 deliberately share a ULID across two originating stores.

**S1. Source creation.** Revision ID `sha256:ed4c2e2fb7119c137e9405a5931e99be5be60ffdfeaaf2b44d2e7e684054e58a`.

```json
{
  "format": "trail-core/event/2-draft",
  "object": {"origin_store_id": "11111111-1111-4111-8111-111111111111", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
  "origin": {"type": "human", "actor_id": "alex"},
  "kind": "brief/source",
  "parents": [],
  "text": "The restore procedure is documented here.",
  "edges": [],
  "annotations": {
    "brief/alias": "notes",
    "core/anchors": [{
      "target": {"scheme": "git-path", "repo": "cb035ba5-d387-4084-be71-8885a5261f8c", "path": "docs/restore.md"},
      "at": {"object_format": "sha1", "commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "blob": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "lines": [10, 25]}
    }]
  }
}
```

**D1. Decision citing S1.** Revision ID `sha256:76ea9085539cfd783ae889e8b2e40fb3554a3084e5f38a51b2e0fb5d96865d89`.

```json
{
  "format": "trail-core/event/2-draft",
  "object": {"origin_store_id": "11111111-1111-4111-8111-111111111111", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAW"},
  "origin": {"type": "human", "actor_id": "alex"},
  "kind": "brief/decision",
  "parents": [],
  "text": "Use the documented restore procedure.",
  "edges": [{
    "verb": "cites",
    "to": {"origin_store_id": "11111111-1111-4111-8111-111111111111", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAV", "revision_id": "sha256:ed4c2e2fb7119c137e9405a5931e99be5be60ffdfeaaf2b44d2e7e684054e58a"}
  }],
  "annotations": {}
}
```

**R1. Review challenging D1.** Revision ID `sha256:99e1e94959436253d9181a2d376d0ca855a921ef0d37923fa816ebc03a3d5f36`.

```json
{
  "format": "trail-core/event/2-draft",
  "object": {"origin_store_id": "22222222-2222-4222-8222-222222222222", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
  "origin": {"type": "human", "actor_id": "blair"},
  "kind": "brief/review",
  "parents": [],
  "text": "The procedure omits the key-recovery step.",
  "edges": [{
    "verb": "contradicts",
    "to": {"origin_store_id": "11111111-1111-4111-8111-111111111111", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAW", "revision_id": "sha256:76ea9085539cfd783ae889e8b2e40fb3554a3084e5f38a51b2e0fb5d96865d89"}
  }],
  "annotations": {"brief/alias": "notes"}
}
```

**R2. Correction of the same review.** Revision ID `sha256:62869a6642a3d028ec1f989125d64e4186557ef2fcefde766827392ce64c091e`.

```json
{
  "format": "trail-core/event/2-draft",
  "object": {"origin_store_id": "22222222-2222-4222-8222-222222222222", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
  "origin": {"type": "human", "actor_id": "blair"},
  "kind": "brief/review",
  "parents": ["sha256:99e1e94959436253d9181a2d376d0ca855a921ef0d37923fa816ebc03a3d5f36"],
  "text": "The procedure omits the offline key-recovery step.",
  "edges": [{
    "verb": "contradicts",
    "to": {"origin_store_id": "11111111-1111-4111-8111-111111111111", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAW", "revision_id": "sha256:76ea9085539cfd783ae889e8b2e40fb3554a3084e5f38a51b2e0fb5d96865d89"}
  }],
  "annotations": {"brief/alias": "notes"}
}
```

### Lookup of the shared alias

In the state following R2, the visible heads S1 and R2 each carry `"brief/alias": "notes"`. This lookup over the two stores returns distinct object keys, sorted bytewise by `origin_store_id` and then `object_ulid`. R1 and R2 represent one review object. D1 has no matching annotation.

Alias lookup request

```json
{"op": "lookup_alias", "key": "brief/alias", "value": "notes"}
```

Alias lookup reply

```json
{
  "objects": [
    {"origin_store_id": "11111111-1111-4111-8111-111111111111", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
    {"origin_store_id": "22222222-2222-4222-8222-222222222222", "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}
  ]
}
```

## What a brief compares

Fix one visible, ancestry-complete history cut. A head is a revision with no child of the same object at that cut. The default brief starts from current heads, retaining each fork's head coordinate, and uses the anchors in that head's snapshot. For a current head that `cites` a source, also compare anchors on that **exact cited revision**. Reverse discovery must produce the same results as following those forward pins. Incoming reviews shown as current likewise come from review heads targeting the exact decision revision. Identify each decision finding by reporting head, evidence coordinate and anchor (target plus pin), so two discovery paths to that finding yield one row.

For example, S2 may replace S1's blob pin or remove its anchor. S2 supplies the source object's current anchors. S1 alone can no longer raise a current alert. A still-current D1 that explicitly cites S1 continues to use S1's original anchor. If D2 becomes the sole head by revising D1 and drops that citation, D1's alert disappears from the default brief. If two decision heads survive and only one cites S1, report the finding on that head alone. An exact revision read or a brief at an earlier cut preserves the historical evidence.

Resolve the selected revision (for example, `HEAD`) to a commit once per brief. Once a pin and repository have the same object format, look up its path at that immutable commit by walking the tree. Ignore the index, staged and unstaged edits, and untracked files. A client that shows working-tree activity labels it separately from these results.

| Observation at the selected commit | Result |
|---|---|
| The bound repository uses a different object format from the pin | `object_format_mismatch`. Check the declared format against the bound repository before resolving the comparison selector or inspecting a path. |
| Final entry is a regular file, mode `100644` or `100755`, with the pinned blob ID in the same object format | `file_unchanged`. A different commit or a change in the executable bit alone leaves file content current. |
| Final entry is a regular file with a different blob ID in the same object format | `file_changed`. The cited file changed. The content difference may lie outside the cited lines. |
| A required entry is absent from a tree that was successfully read | `path_missing`. Renames connect two logical targets only through an explicit mapping. |
| Final entry is a symlink (`120000`), directory (`040000`) or submodule gitlink (`160000`), or a non-tree entry blocks an intermediate component | `unsupported_entry_type`, with the observed kind and component. Traverse directories only as prefixes. Never follow symlinks or enter a submodule to find substitute evidence. |
| The selector cannot resolve to an available commit | `commit_unavailable`. |
| An object needed for the operation cannot be read, for example a missing subtree in a partial clone | `object_unavailable`. The path's absence has not been established. |

A pin can be created only for a regular file. Comparing tree entries needs their blob IDs. Opening the old content also requires the pinned blob itself. A brief reports the observed change. The client decides whether a decision or a previously rejected approach deserves reconsideration.

## Five-step paper walkthrough

In the table, `S1`, `D1` and `R1` stand for exact revision coordinates `(origin_store_id, object_ulid, revision_id)`. All readers have access to the same published events at the same cut.

| Step | Input and operation | Observable result and authority |
|---|---|---|
| 1. Share a decision | Alex publishes the source event above as S1 and decision D1, "Use the documented restore procedure." D1 has a `cites` edge to S1. Alex shares D1's coordinate. | A reader can open D1, S1 and the pinned lines. Alex authored the decision. The Git tree establishes the file and blob. |
| 2. Record a stance | Blair publishes review R1, "The procedure omits the key-recovery step," with a `contradicts` edge to D1. Had Blair confirmed D1, the edge would be `verifies`. | R1 retains its author, exact target and stance. The client decides whether to accept the objection and set the approach aside. |
| 3. Discover from the original | A reader starts with D1 alone and requests incoming pinned relationships at that coordinate. | The reader finds R1, Blair's words and the challenge. It can follow D1's outgoing citation to S1. No review ID needs to be shared privately. |
| 4. Revisit after a change | A later adopted commit adds the missing procedure at the same path with a new blob. Look up S1 by logical target, follow its incoming `cites` edge to D1, then find R1. | The brief returns D1 with `file_changed` and Blair's original objection. A client may mark the approach for reassessment. Blair's objection remains attached to D1. Accepting a revised approach requires a new judgment. S1 still opens the old lines. If a commit had changed only another file, the result would be `file_unchanged`. |
| 5. Replace the client | A different client with the same events, Git repository binding and selected commit reconstructs the lookups. Blair's correction R2 names R1 as a parent. At the later cut, R2 supplies the current review. | Both clients can return the same coordinates, stance and file result. The old review remains readable at R1. Local acceptance, priority and presentation may differ. |

## Claim, clear and reclaim

Send a CAS request to one ref authority. The request has exactly `op` (the literal `cas`), `ref_key`, `caller`, `request_id` (nonempty strings), `expected_generation` (a nonnegative safe integer) and `target`. A non-null target is the full flat coordinate defined in the edge schema. To clear a ref, send JSON `null`.

Request A claims the work at generation 0 using D1 as its target.

```json
{
  "op": "cas",
  "ref_key": "refs/work/restore",
  "caller": "alex",
  "request_id": "A",
  "expected_generation": 0,
  "target": {
    "origin_store_id": "11111111-1111-4111-8111-111111111111",
    "object_ulid": "01ARZ3NDEKTSV4RRFFQ69G5FAW",
    "revision_id": "sha256:76ea9085539cfd783ae889e8b2e40fb3554a3084e5f38a51b2e0fb5d96865d89"
  }
}
```

Within that authority, reserve **`(caller, request_id)`** for accepted requests across all its ref keys. After checking the request shape, look up the receipt first. The same `(ref_key, expected_generation, target)` returns the original receipt. Changing any of those three, including using a different ref key, returns `request_id_conflict`. Both checks use decoded field values and coordinate equality.

For a fresh request, an empty, never-written ref has generation 0. A stale generation returns `generation_conflict` first. At the expected generation, a non-null coordinate must resolve in the authority's store to that revision of that object. A missing revision or one belonging to another object returns `target_not_found`. If the current generation is the largest safe integer, reject a fresh advance with `generation_exhausted`. A fresh rejection leaves the ref unchanged and does not consume the request ID. On success, atomically advance by one, set the target and retain the receipt `{"code":"ok","generation":<new generation>,"target":<coordinate or null>}`. A rejection returns `{"code":"<error code>"}`. An unrecognized control field or invalid request shape returns `invalid_request` before any lookup.

| Request, in order | Authority result | Ref after the request |
|---|---|---|
| Alex claims at expected 0 with request A, targeting D1 | Accept A and record its receipt | Generation 1, D1 |
| Alex clears at expected 1 with request B, targeting `null` | Accept B and record its receipt | Generation 2, empty |
| Blair claims at expected 2 with request C, targeting D1 | Accept C and record its receipt | Generation 3, D1 |
| Alex repeats B with its original intent | Return B's original generation-2 receipt | Generation 3, D1 |
| Alex sends a fresh request based on generation 1 | Return `generation_conflict` | Generation 3, D1 |

Clearing advances the generation. An earlier observation stays obsolete even when the target returns to the same value. Reusing an accepted request ID for a different intent is a request conflict. Lease timing and cross-store ref arbitration belong to later capabilities.
