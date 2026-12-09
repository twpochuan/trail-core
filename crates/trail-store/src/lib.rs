#![forbid(unsafe_code)]

mod error;
mod events;
mod projections;
mod queries;
mod recovery;
mod refs;

pub use error::StoreError;
pub use events::StoredRevision;
use rusqlite::{Connection, OpenFlags, TransactionBehavior};
use serde_json::Value;
use std::path::Path;

const SCHEMA: &str = "
    CREATE TABLE IF NOT EXISTS authority (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        store_id TEXT NOT NULL
    );
    INSERT INTO authority(singleton, store_id)
    SELECT 1, lower(
        hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' ||
        substr(hex(randomblob(2)), 2) || '-' || substr('89ab', 1 + (random() & 3), 1) ||
        substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))
    ) WHERE NOT EXISTS (SELECT 1 FROM authority);
    CREATE TABLE IF NOT EXISTS events (
        revision_id TEXT PRIMARY KEY NOT NULL,
        origin_store_id TEXT NOT NULL,
        object_ulid TEXT NOT NULL,
        kind TEXT NOT NULL,
        is_creation INTEGER NOT NULL CHECK (is_creation IN (0, 1)),
        canonical BLOB NOT NULL
    );
    CREATE UNIQUE INDEX IF NOT EXISTS one_creation ON events(origin_store_id, object_ulid)
        WHERE is_creation = 1;
    CREATE TABLE IF NOT EXISTS parents (
        child_id TEXT NOT NULL REFERENCES events(revision_id),
        parent_id TEXT NOT NULL REFERENCES events(revision_id),
        PRIMARY KEY (child_id, parent_id)
    ) WITHOUT ROWID;
";

/// Local authority holding immutable event snapshots.
pub struct Store {
    connection: Connection,
    store_id: String,
}

impl Store {
    /// Initialize an authority or reopen the one already present in the directory.
    pub fn init(dir: &Path) -> Result<Self, StoreError> {
        Self::init_with_journal(dir, None)
    }

    /// Set the journal explicitly when requested; new local authorities default to WAL.
    pub fn init_with_journal(dir: &Path, wal: Option<bool>) -> Result<Self, StoreError> {
        std::fs::create_dir_all(dir).map_err(StoreError::io)?;
        let mut connection = connect(dir, OpenFlags::SQLITE_OPEN_CREATE)?;
        let initialized: bool = connection.query_row(
            "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='authority')",
            [], |row| row.get(0)).map_err(StoreError::sqlite)?;
        if let Some(wal) = wal.or_else(|| (!initialized).then_some(true)) {
            recovery::journal(&connection, wal)?;
        }
        let tx = connection
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(StoreError::sqlite)?;
        tx.execute_batch(SCHEMA).map_err(StoreError::sqlite)?;
        tx.commit().map_err(StoreError::sqlite)?;
        Self::load(connection)
    }

    /// Open a store created by init.
    pub fn open(dir: &Path) -> Result<Self, StoreError> {
        Self::load(connect(dir, OpenFlags::empty())?)
    }

    fn load(mut connection: Connection) -> Result<Self, StoreError> {
        let store_id = connection
            .query_row(
                "SELECT store_id FROM authority WHERE singleton = 1",
                [],
                |row| row.get(0),
            )
            .map_err(StoreError::sqlite)?;
        projections::ensure_schema(&mut connection)?;
        refs::ensure_schema(&mut connection)?;
        Ok(Self {
            connection,
            store_id,
        })
    }

    /// Decode client input with the same lexical JSON profile as other wire requests.
    pub fn decode_request(raw: &[u8]) -> Result<Value, StoreError> {
        trail_model::parse_json(raw).map_err(|error| {
            StoreError::new(
                if error == trail_model::WireError::ResourceLimit {
                    "resource_limit"
                } else {
                    "invalid_request"
                },
                error.to_string(),
            )
        })
    }

    /// Check the shape of a Git anchor before a client opens user-supplied JSON.
    pub fn validate_anchor(anchor: &Value) -> Result<(), StoreError> {
        if anchor["target"]["scheme"] != "git-path" {
            return Err(StoreError::new(
                "unsupported_scheme",
                "Expected a git-path anchor",
            ));
        }
        trail_model::validate_anchors(&serde_json::json!([anchor]))
            .map_err(|error| StoreError::new("invalid_request", error.to_string()))
    }

    pub fn is_coordinate(value: &Value) -> bool {
        trail_model::valid_coordinate(value)
    }

    /// Allocate a ULID with a 48-bit Unix millisecond prefix and 80 random bits.
    pub fn new_object_key(&self) -> Result<Value, StoreError> {
        use std::time::{SystemTime, UNIX_EPOCH};
        let millis = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|err| StoreError::new("clock_error", err.to_string()))?
            .as_millis();
        if millis >= 1u128 << 48 {
            return Err(StoreError::new(
                "clock_error",
                "ULID timestamp exceeds 48 bits",
            ));
        }
        let entropy: [u8; 10] = self
            .connection
            .query_row("SELECT randomblob(10)", [], |row| row.get(0))
            .map_err(StoreError::sqlite)?;
        let mut bits = entropy
            .into_iter()
            .fold(millis, |v, b| (v << 8) | u128::from(b));
        let mut name = [0u8; 26];
        let alphabet = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";
        for digit in name.iter_mut().rev() {
            *digit = alphabet[(bits & 31) as usize];
            bits >>= 5;
        }
        Ok(
            serde_json::json!({"origin_store_id": self.store_id, "object_ulid": String::from_utf8_lossy(&name)}),
        )
    }

    pub fn store_id(&self) -> &str {
        &self.store_id
    }

    /// Verify and atomically admit one complete event body.
    pub fn ingest(&mut self, raw: &[u8]) -> Result<StoredRevision, StoreError> {
        events::ingest(&mut self.connection, raw)
    }

    /// Admit all verified packet records in one write transaction.
    pub fn import_packet(&mut self, input: &[u8]) -> Result<usize, StoreError> {
        events::import_packet(&mut self.connection, input)
    }

    pub fn export_packet(&self) -> Result<Value, StoreError> {
        events::export_packet(&self.connection)
    }

    pub fn heads(&self, origin: &str, object: &str) -> Result<Value, StoreError> {
        queries::heads(&self.connection, origin, object)
    }

    pub fn incoming(
        &self,
        origin: &str,
        object: &str,
        revision: &str,
    ) -> Result<Value, StoreError> {
        queries::incoming(&self.connection, origin, object, revision)
    }

    pub fn lookup_alias(&self, request: &[u8]) -> Result<Value, StoreError> {
        let (key, value) = refs::alias_request(request)?;
        queries::aliases(&self.connection, &key, &value)
    }

    pub fn anchors(&self, repo: &str, path: &str) -> Result<Value, StoreError> {
        queries::anchors(&self.connection, repo, path)
    }

    pub fn brief_for_path(&mut self, repo: &str, path: &str) -> Result<Value, StoreError> {
        queries::brief_for_path(&mut self.connection, repo, path)
    }

    pub fn brief_for_object(&mut self, origin: &str, object: &str) -> Result<Value, StoreError> {
        queries::brief_for_object(&mut self.connection, origin, object)
    }

    pub fn ref_get(&self, key: &str) -> Result<Value, StoreError> {
        refs::get(&self.connection, key)
    }

    pub fn ref_cas(&mut self, request: &[u8]) -> Result<Value, StoreError> {
        refs::cas(&mut self.connection, request)
    }

    /// Take a consistent snapshot of committed history, local refs and accepted receipts.
    pub fn backup(&self, new_directory: &Path) -> Result<(), StoreError> {
        recovery::backup(&self.connection, new_directory)
    }

    /// Recompute derived indexes from the immutable event bodies.
    pub fn rebuild_indexes(&mut self) -> Result<(), StoreError> {
        projections::rebuild(&mut self.connection)
    }

    /// Read the exact canonical bytes at a full coordinate.
    pub fn get(&self, origin: &str, object: &str, revision: &str) -> Result<Vec<u8>, StoreError> {
        events::get(&self.connection, origin, object, revision)
    }

    /// Check that a proposed local ref target resolves to this exact revision.
    pub fn resolve_ref_target(
        &self,
        origin: &str,
        object: &str,
        revision: &str,
    ) -> Result<(), StoreError> {
        refs::resolve_target(&self.connection, origin, object, revision)
    }
}

fn connect(dir: &Path, flags: OpenFlags) -> Result<Connection, StoreError> {
    let connection = Connection::open_with_flags(
        dir.join("trail.sqlite3"),
        flags | OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )
    .map_err(StoreError::sqlite)?;
    connection
        .pragma_update(None, "foreign_keys", true)
        .map_err(StoreError::sqlite)?;
    Ok(connection)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    const ORIGIN: &str = "11111111-1111-4111-8111-111111111111";
    const OBJECT: &str = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const OTHER: &str = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const MISSING: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000000";

    fn store() -> Store {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch(SCHEMA).unwrap();
        Store::load(db).unwrap()
    }

    fn body(object: &str, kind: &str, text: &str, parents: &[&str]) -> Vec<u8> {
        let mut parents = parents.to_vec();
        parents.sort_unstable();
        serde_json::to_vec(&json!({
            "format": "trail-core/event/2-draft",
            "object": {"origin_store_id": ORIGIN, "object_ulid": object},
            "origin": {"type": "human", "actor_id": "ada"},
            "kind": kind, "text": text, "parents": parents, "annotations": {}, "edges": []
        }))
        .unwrap()
    }

    #[test]
    fn local_ref_target_requires_every_coordinate_field() {
        let mut store = store();
        let event = body(OBJECT, "brief/source", "low priority", &[]);
        let revision = store.ingest(&event).unwrap().revision_id;
        store.resolve_ref_target(ORIGIN, OBJECT, &revision).unwrap();
        for (origin, object, revision) in [
            (ORIGIN, OTHER, revision.as_str()),
            ("22222222-2222-4222-8222-222222222222", OBJECT, &revision),
            (ORIGIN, OBJECT, MISSING),
        ] {
            assert_eq!(
                store
                    .resolve_ref_target(origin, object, revision)
                    .unwrap_err()
                    .code(),
                "target_not_found"
            );
            assert_eq!(
                store.get(origin, object, revision).unwrap_err().code(),
                "revision_not_found"
            );
        }
    }

    #[test]
    fn one_root_per_key_and_merge_parents_form_a_strict_antichain() {
        let mut store = store();
        let root = body(OBJECT, "brief/source", "root", &[]);
        let a = store.ingest(&root).unwrap().revision_id;
        assert_eq!(store.ingest(&root).unwrap().revision_id, a);
        let b = store
            .ingest(&body(OBJECT, "brief/source", "left", &[&a]))
            .unwrap()
            .revision_id;
        let c = store
            .ingest(&body(OBJECT, "brief/source", "right", &[&a]))
            .unwrap()
            .revision_id;
        let merge = store
            .ingest(&body(OBJECT, "brief/source", "merge", &[&b, &c]))
            .unwrap()
            .revision_id;
        for (bad, code) in [
            (
                body(OBJECT, "brief/source", "second root", &[]),
                "origin_conflict",
            ),
            (
                body(OTHER, "brief/source", "alien parent", &[&b]),
                "cross_object_parent",
            ),
            (
                body(OBJECT, "brief/review", "changed kind", &[&c]),
                "kind_mismatch",
            ),
            (
                body(OBJECT, "brief/source", "unknown parent", &[MISSING]),
                "missing_parent",
            ),
            (
                body(OBJECT, "brief/source", "related parents", &[&merge, &a]),
                "related_merge_parents",
            ),
        ] {
            assert_eq!(store.ingest(&bad).unwrap_err().code(), code);
        }
        assert_eq!(store.get(ORIGIN, OBJECT, &a).unwrap(), root);
        let count: u32 = store
            .connection
            .query_row("SELECT COUNT(*) FROM events", [], |row| row.get(0))
            .unwrap();
        assert_eq!(count, 4);
    }
}
