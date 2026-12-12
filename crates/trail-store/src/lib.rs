#![forbid(unsafe_code)]

mod error;
mod events;
mod projections;
mod queries;
mod recovery;
mod refs;

pub use error::StoreError;
pub use queries::{BriefFacts, HeadFacts, Review};
use rusqlite::{Connection, OpenFlags, TransactionBehavior};
use serde_json::Value;
use std::path::Path;
pub use trail_model::Coordinate as StoredRevision;

const SCHEMA_VERSION: i64 = 1;
const SCHEMA: &str = "
    CREATE TABLE authority (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        store_id TEXT NOT NULL
    );
    INSERT INTO authority(singleton, store_id)
    SELECT 1, lower(
        hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' ||
        substr(hex(randomblob(2)), 2) || '-' || substr('89ab', 1 + (random() & 3), 1) ||
        substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))
    );
    CREATE TABLE events (
        revision_id TEXT PRIMARY KEY NOT NULL,
        origin_store_id TEXT NOT NULL,
        object_ulid TEXT NOT NULL,
        kind TEXT NOT NULL,
        is_creation INTEGER NOT NULL CHECK (is_creation IN (0, 1)),
        canonical BLOB NOT NULL
    );
";

fn current_schema(db: &Connection) -> Result<bool, StoreError> {
    match db
        .pragma_query_value(None, "user_version", |row| row.get(0))
        .map_err(StoreError::sqlite)?
    {
        SCHEMA_VERSION => Ok(true),
        0 => Ok(false),
        _ => Err(StoreError::new(
            "unsupported_store_schema",
            "Unsupported store schema",
        )),
    }
}

fn authority(db: &Connection) -> Result<String, StoreError> {
    let id: String = db
        .query_row(
            "SELECT store_id FROM authority WHERE singleton = 1",
            [],
            |row| row.get(0),
        )
        .map_err(StoreError::sqlite)?;
    if !trail_model::is_uuid(&id) {
        return Err(StoreError::new("store_database", "Invalid store identity"));
    }
    Ok(id)
}

// Only a new store or an unversioned WP-01 store can acquire empty ref tables.
fn initialize(db: &mut Connection, create: bool, wal: Option<bool>) -> Result<bool, StoreError> {
    if current_schema(db)? {
        return Ok(false);
    }
    // SQLite changes journal mode outside transactions. Choose it before any
    // other opener can observe a completed schema for a new store.
    if create
        && db
            .query_row(
                "SELECT NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*')",
                [],
                |row| row.get::<_, bool>(0),
            )
            .map_err(StoreError::sqlite)?
    {
        recovery::journal(db, wal.unwrap_or(true))?;
    }
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    // A competing initializer may already have finished while we waited.
    if current_schema(&tx)? {
        return Ok(false);
    }
    let (total, durable, other): (u32, u32, u32) = tx
        .query_row(
            "SELECT count(*),
                count(*) FILTER (WHERE type='table' AND name IN ('authority','events')),
                count(*) FILTER (WHERE name NOT IN ('authority','events','parents','one_creation'))
         FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .map_err(StoreError::sqlite)?;
    match (total, durable, other) {
        (0, _, _) if create => tx.execute_batch(SCHEMA).map_err(StoreError::sqlite)?,
        (0, _, _) => {
            return Err(StoreError::new(
                "store_database",
                "Store has not been initialized",
            ))
        }
        (_, 2, 0) => {
            authority(&tx)?;
        }
        _ => {
            return Err(StoreError::new(
                "unsupported_store_schema",
                "Unknown legacy schema",
            ))
        }
    }
    tx.execute_batch(refs::SCHEMA).map_err(StoreError::sqlite)?;
    projections::rebuild(&tx)?;
    tx.pragma_update(None, "user_version", SCHEMA_VERSION)
        .map_err(StoreError::sqlite)?;
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(total == 0)
}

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
        Self::load(connect(dir, OpenFlags::SQLITE_OPEN_CREATE)?, true, wal)
    }

    /// Open a store created by init.
    pub fn open(dir: &Path) -> Result<Self, StoreError> {
        Self::load(connect(dir, OpenFlags::empty())?, false, None)
    }

    fn load(
        mut connection: Connection,
        create: bool,
        wal: Option<bool>,
    ) -> Result<Self, StoreError> {
        let fresh = initialize(&mut connection, create, wal)?;
        let complete: bool = connection
            .query_row(
                "SELECT count(*)=4 FROM sqlite_schema WHERE type='table'
                 AND name IN ('authority','events','refs','ref_receipts')",
                [],
                |row| row.get(0),
            )
            .map_err(StoreError::sqlite)?;
        if !complete {
            return Err(StoreError::new(
                "store_database",
                "Missing durable store tables",
            ));
        }
        let store_id = authority(&connection)?;
        if let Some(wal) = wal.filter(|_| !fresh) {
            recovery::journal(&connection, wal)?;
        }
        Ok(Self {
            connection,
            store_id,
        })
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
        events::ingest(&mut self.connection, trail_model::decode_event(raw)?)
    }

    /// Admit a locally constructed event. Always use ingest for external bytes.
    pub fn ingest_value(&mut self, body: Value) -> Result<StoredRevision, StoreError> {
        events::ingest(&mut self.connection, trail_model::build_event(body)?)
    }

    /// Check an exact coordinate without copying the canonical body.
    pub fn contains(&self, key: &StoredRevision) -> Result<bool, StoreError> {
        events::has_coordinate(
            &self.connection,
            &key.origin_store_id,
            &key.object_ulid,
            &key.revision_id,
        )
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

    pub fn brief_for_path(&mut self, repo: &str, path: &str) -> Result<BriefFacts, StoreError> {
        queries::brief_for_path(&mut self.connection, repo, path)
    }

    pub fn brief_for_object(
        &mut self,
        origin: &str,
        object: &str,
    ) -> Result<BriefFacts, StoreError> {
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
        let tx = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(StoreError::sqlite)?;
        projections::rebuild(&tx)?;
        tx.commit().map_err(StoreError::sqlite)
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
        Store::load(db, false, None).unwrap()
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
    fn failed_journal_selection_leaves_no_ready_schema() {
        // An in-memory database cannot switch to WAL.
        let mut db = Connection::open_in_memory().unwrap();
        assert_eq!(
            initialize(&mut db, true, None).unwrap_err().code(),
            "journal_unavailable"
        );
        assert!(!current_schema(&db).unwrap());
        assert!(!db.table_exists(None, "authority").unwrap());
    }

    #[test]
    fn local_and_wire_events_round_trip_unknown_metadata() {
        let mut event =
            trail_model::parse_json(&body(OBJECT, "brief/source", "shared", &[])).unwrap();
        event["annotations"]["example/data"] = json!({"$serde_json::private::Number": "37"});
        let mut writer = store();
        let key = writer.ingest_value(event.clone()).unwrap();
        assert_eq!(
            key,
            writer.ingest(&serde_json::to_vec(&event).unwrap()).unwrap()
        );
        let packet = writer.export_packet().unwrap();
        assert_eq!(packet["events"][0]["body"], event);
        let mut receiver = store();
        assert_eq!(
            receiver
                .import_packet(&serde_json::to_vec(&packet).unwrap())
                .unwrap(),
            1
        );
        assert!(receiver.contains(&key).unwrap());
        event["annotations"]["example/data"] = json!(1.5);
        assert_eq!(
            writer.ingest_value(event).unwrap_err().code(),
            "invalid_event"
        );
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
        let canonical = trail_model::decode_event(&root).unwrap().canonical;
        assert_eq!(store.get(ORIGIN, OBJECT, &a).unwrap(), canonical);
        let count: u32 = store
            .connection
            .query_row("SELECT COUNT(*) FROM events", [], |row| row.get(0))
            .unwrap();
        assert_eq!(count, 4);
    }
}
