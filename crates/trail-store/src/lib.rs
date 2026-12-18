#![forbid(unsafe_code)]

mod cuts;
mod error;
mod events;
mod integrity;
mod pages;
mod projections;
mod queries;
mod recovery;
mod refs;
mod request;
mod schema;

pub use error::StoreError;
pub use queries::{BriefFacts, HeadFacts, Review};
use rusqlite::{Connection, OpenFlags, TransactionBehavior};
use serde_json::Value;
use std::path::Path;
pub use trail_model::Coordinate as StoredRevision;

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
        let store_id = schema::load(&mut connection, create, wal)?;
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

    /// Retain the committed event set for later requests. No event bodies are copied.
    pub fn event_cut(&mut self) -> Result<Value, StoreError> {
        cuts::capture(&mut self.connection, &self.store_id)
    }

    /// Read a count- and byte-bounded page at a retained cut. The byte limit
    /// includes the LF after the compact JSON response.
    pub fn event_page(&mut self, request: &[u8]) -> Result<Value, StoreError> {
        pages::read(&mut self.connection, request)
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

    /// Inspect an accepted request at a named authority without migrating
    /// the store or attempting CAS. A missing receipt is local to this copy.
    pub fn read_ref_receipt(dir: &Path, request: &[u8]) -> Result<Value, StoreError> {
        let mut db = read_only(dir)?;
        let tx = db.transaction().map_err(StoreError::sqlite)?;
        if !schema::current_schema(&tx)? {
            return Err(StoreError::new(
                "unsupported_store_schema",
                "Receipt lookup requires an initialized store with local refs",
            ));
        }
        refs::receipt(&tx, &schema::current_authority(&tx)?, request)
    }

    pub fn ref_cas(&mut self, request: &[u8]) -> Result<Value, StoreError> {
        refs::cas(&mut self.connection, request)
    }

    /// Check a single committed snapshot against an isolated replay.
    pub fn check(&mut self) -> Result<Value, StoreError> {
        let tx = self.connection.transaction().map_err(StoreError::sqlite)?;
        integrity::verify(&tx, false)
    }

    /// Back up or restore a store without opening the source for writes.
    /// A recognized legacy schema is upgraded only in the new copy.
    pub fn copy_verified(source: &Path, destination: &Path) -> Result<Value, StoreError> {
        let db = read_only(source)?;
        schema::current_schema(&db)?;
        recovery::backup(&db, destination)
    }

    /// Take a consistent snapshot of committed history, local refs and accepted receipts.
    pub fn backup(&self, new_directory: &Path) -> Result<(), StoreError> {
        recovery::backup(&self.connection, new_directory).map(|_| ())
    }

    /// Recompute derived indexes from the immutable event bodies.
    pub fn rebuild_indexes(&mut self) -> Result<(), StoreError> {
        let tx = self
            .connection
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(StoreError::sqlite)?;
        integrity::verify(&tx, true)?;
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

fn read_only(dir: &Path) -> Result<Connection, StoreError> {
    Connection::open_with_flags(dir.join("trail.sqlite3"), OpenFlags::SQLITE_OPEN_READ_ONLY)
        .map_err(StoreError::sqlite)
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
    use crate::schema::{current_schema, initialize};
    use serde_json::json;

    mod merges;

    const ORIGIN: &str = "11111111-1111-4111-8111-111111111111";
    const OBJECT: &str = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const OTHER: &str = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const MISSING: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000000";

    fn store() -> Store {
        let db = Connection::open_in_memory().unwrap();
        schema::create_current(&db).unwrap();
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
        let cut = writer.event_cut().unwrap();
        let req = json!({"op":"page","cut":cut["cut"],"query":{"exact":key},
            "after":null,"limit":1,"max_bytes":4096});
        let page = writer
            .event_page(&serde_json::to_vec(&req).unwrap())
            .unwrap();
        assert_eq!(page["items"][0]["body"], event);
        assert_eq!(page["items"][0]["current"], true);
        assert_eq!(page["next"], Value::Null);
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
        let side = store
            .ingest(&body(OBJECT, "brief/source", "side", &[&a]))
            .unwrap()
            .revision_id;
        // Both b and c already have a child, but neither is an ancestor
        // of the other or of the new side branch.
        store
            .ingest(&body(OBJECT, "brief/source", "alternate", &[&b, &c, &side]))
            .unwrap();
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
            (
                body(
                    OBJECT,
                    "brief/source",
                    "mixed parents",
                    &[&b, &merge, &side],
                ),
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
        assert_eq!(count, 6);
    }
}
