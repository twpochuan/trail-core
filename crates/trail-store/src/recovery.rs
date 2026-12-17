use crate::{error::StoreError, integrity, schema};
use rusqlite::Connection;
use serde_json::Value;
use std::fs::{self, OpenOptions};
use std::path::Path;

pub(crate) fn backup(db: &Connection, destination: &Path) -> Result<Value, StoreError> {
    fs::create_dir_all(destination).map_err(StoreError::io)?;
    let destination = fs::canonicalize(destination).map_err(StoreError::io)?;
    let file = destination.join("trail.sqlite3");
    for name in [
        "trail.sqlite3",
        "trail.sqlite3-wal",
        "trail.sqlite3-shm",
        "trail.sqlite3-journal",
    ] {
        if destination
            .join(name)
            .try_exists()
            .map_err(StoreError::io)?
        {
            return Err(StoreError::new(
                "backup_exists",
                "Choose a fresh destination",
            ));
        }
    }
    let nonce: String = db
        .query_row("SELECT lower(hex(randomblob(16)))", [], |r| r.get(0))
        .map_err(StoreError::sqlite)?;
    let scratch = destination.join(format!(".backup-{nonce}"));
    let mut options = OpenOptions::new();
    options.create_new(true).write(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    // Release the reservation handle before SQLite opens the same file for the snapshot.
    drop(options.open(&scratch).map_err(StoreError::io)?);
    let result: Result<_, StoreError> = (|| {
        #[cfg(unix)]
        let filename = {
            use std::os::unix::ffi::OsStrExt;
            scratch.as_os_str().as_bytes()
        };
        #[cfg(not(unix))]
        let filename = scratch
            .to_str()
            .ok_or_else(|| {
                StoreError::new(
                    "store_io",
                    "SQLite requires a UTF-8 destination path on this platform",
                )
            })?
            .as_bytes();
        db.execute("VACUUM INTO CAST(?1 AS TEXT)", [filename])
            .map_err(StoreError::sqlite)?;
        // Verify the actual snapshot before exposing its final name. The live
        // authority may have advanced while the copy was being made.
        let report = {
            let mut copy =
                Connection::open_with_flags(&scratch, rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE)
                    .map_err(StoreError::sqlite)?;
            copy.pragma_update(None, "foreign_keys", true)
                .map_err(StoreError::sqlite)?;
            schema::load(&mut copy, false, None)?;
            let tx = copy.transaction().map_err(StoreError::sqlite)?;
            integrity::verify(&tx, false)?
        };
        OpenOptions::new()
            .write(true)
            .open(&scratch)
            .and_then(|file| file.sync_all())
            .map_err(StoreError::io)?;
        fs::hard_link(&scratch, &file).map_err(|error| {
            if error.kind() == std::io::ErrorKind::AlreadyExists {
                StoreError::new("backup_exists", "The destination store already exists")
            } else {
                StoreError::io(error)
            }
        })?;
        Ok(report)
    })();
    let cleanup = fs::remove_file(scratch).map_err(StoreError::io);
    let report = result?;
    cleanup?;
    Ok(report)
}

#[cfg(test)]
mod tests {
    use crate::{BriefFacts, Store};
    use rusqlite::{params, Connection};
    use serde_json::{json, Value};
    use std::path::PathBuf;

    const S1: &[u8] = include_bytes!("../../../fixtures/event-2-draft/valid/S1.json");
    const D1: &[u8] = include_bytes!("../../../fixtures/event-2-draft/valid/D1.json");
    const R1: &[u8] = include_bytes!("../../../fixtures/event-2-draft/valid/R1.json");
    const R2: &[u8] = include_bytes!("../../../fixtures/event-2-draft/valid/R2.json");
    const CLAIM: &[u8] = include_bytes!("../../../fixtures/event-2-draft/cas/claim.json");
    const A: &str = "11111111-1111-4111-8111-111111111111";
    const B: &str = "22222222-2222-4222-8222-222222222222";
    const NOTE: &str = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const DECISION: &str = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
    const REPO: &str = "cb035ba5-d387-4084-be71-8885a5261f8c";
    const TARGET: &str = "docs/restore.md";
    const KEY: &str = "refs/work/restore";
    const ALIAS: &[u8] = br#"{"op":"lookup_alias","key":"brief/alias","value":"notes"}"#;

    struct Directory(PathBuf);

    impl Directory {
        fn new() -> Self {
            let nonce: String = Connection::open_in_memory()
                .unwrap()
                .query_row("SELECT lower(hex(randomblob(16)))", [], |row| row.get(0))
                .unwrap();
            let path = std::env::temp_dir().join(format!("trail-recovery-{nonce}"));
            std::fs::create_dir(&path).unwrap();
            Self(path)
        }
    }

    impl Drop for Directory {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn state(store: &mut Store, decision: &str) -> (Value, BriefFacts, BriefFacts) {
        (
            json!({
                "id":store.store_id(), "packet":store.export_packet().unwrap(),
                "heads":store.heads(B,NOTE).unwrap(), "alias":store.lookup_alias(ALIAS).unwrap(),
                "edges":store.incoming(A,DECISION,decision).unwrap(),
                "anchors":store.anchors(REPO,TARGET).unwrap(), "ref":store.ref_get(KEY).unwrap()
            }),
            store.brief_for_path(REPO, TARGET).unwrap(),
            store.brief_for_object(A, DECISION).unwrap(),
        )
    }

    fn count(db: &Connection) -> i64 {
        db.query_row("SELECT count(*) FROM events", [], |row| row.get(0))
            .unwrap()
    }

    #[test]
    fn active_reader_backup_and_index_rebuild_preserve_event_and_ref_history() {
        let dir = Directory::new();
        let dbpath = dir.0.join("trail.sqlite3");
        let db = Connection::open(&dbpath).unwrap();
        crate::schema::journal(&db, true).unwrap();
        db.execute_batch(include_str!("../../../fixtures/wp-01.sql"))
            .unwrap();
        let original_id: String = db
            .query_row("SELECT store_id FROM authority", [], |row| row.get(0))
            .unwrap();
        let source = trail_model::decode_event(S1).unwrap();
        db.execute(
            "INSERT INTO events VALUES (?1,?2,?3,?4,1,?5)",
            params![
                source.revision_id,
                source.origin_store_id,
                source.object_ulid,
                source.kind,
                source.canonical
            ],
        )
        .unwrap();
        drop(db);
        let mut writer = Store::open(&dir.0).unwrap();
        assert_eq!(writer.store_id(), original_id);
        assert_eq!(
            writer.lookup_alias(ALIAS).unwrap()["objects"]
                .as_array()
                .unwrap()
                .len(),
            1
        );
        let decision = writer.ingest(D1).unwrap().revision_id;
        writer.ingest(R1).unwrap();
        let reader = crate::read_only(&dir.0).unwrap();
        assert!(reader.is_readonly(rusqlite::MAIN_DB).unwrap());
        reader.execute_batch("BEGIN").unwrap();
        assert_eq!(count(&reader), 3);
        let review = writer.ingest(R2).unwrap().revision_id;

        // One review object retains an open fork after two other branches merge.
        let mut branch: Value = serde_json::from_slice(R2).unwrap();
        branch["annotations"] = json!({});
        let mut append = |text: &str, mut parents: Vec<&str>| {
            parents.sort_unstable();
            branch["parents"] = json!(parents);
            branch["text"] = json!(text);
            writer
                .ingest(&serde_json::to_vec(&branch).unwrap())
                .unwrap()
                .revision_id
        };
        let left = append("First follow-up", vec![&review]);
        let right = append("Second follow-up", vec![&review]);
        let merged = append("Both follow-ups", vec![&left, &right]);
        let mut fork: Value = serde_json::from_slice(R2).unwrap();
        fork["parents"] = json!([review]);
        fork["text"] = json!("Separate concern");
        let fork = writer
            .ingest(&serde_json::to_vec(&fork).unwrap())
            .unwrap()
            .revision_id;
        let receipt = writer.ref_cas(CLAIM).unwrap();
        let mut clear: Value = serde_json::from_slice(CLAIM).unwrap();
        clear["target"] = Value::Null;
        clear["expected_generation"] = json!(1);
        clear["request_id"] = json!("B");
        let clear = serde_json::to_vec(&clear).unwrap();
        let cleared = writer.ref_cas(&clear).unwrap();
        assert_eq!(cleared, json!({"code":"ok","generation":2,"target":null}));

        // The held reader predates the claim. A new lookup must see the
        // committed receipt in the WAL even though the ref is already clear.
        let query = json!({"op":"receipt","store_id":original_id,"caller":"alex","request_id":"A"});
        let found = Store::read_ref_receipt(&dir.0, &serde_json::to_vec(&query).unwrap()).unwrap();
        assert_eq!(found["receipt"]["reply"], receipt);

        let before = state(&mut writer, &decision);
        let (snapshot, brief, object_brief) = &before;
        assert_eq!(snapshot["packet"]["events"].as_array().unwrap().len(), 8);
        let mut expected_heads = [merged.as_str(), fork.as_str()];
        expected_heads.sort_unstable();
        for (head, id) in snapshot["heads"]
            .as_array()
            .unwrap()
            .iter()
            .zip(expected_heads)
        {
            assert_eq!(head["revision_id"], id);
        }
        assert_eq!(snapshot["heads"].as_array().unwrap().len(), 2);
        assert_eq!(
            snapshot["alias"],
            json!({"objects":[
            {"origin_store_id":A,"object_ulid":NOTE},{"origin_store_id":B,"object_ulid":NOTE}]})
        );
        assert_eq!(
            snapshot["anchors"][0]["evidence"]["revision_id"],
            source.revision_id
        );
        assert_eq!(
            object_brief.heads[0].citations[0].revision_id,
            source.revision_id
        );
        assert_eq!(object_brief.heads[0].reviews.len(), 2);
        assert_eq!(brief.heads.len(), 2);
        assert_eq!(snapshot["ref"]["generation"], 2);
        assert!(snapshot["ref"]["target"].is_null());

        let db = Connection::open(&dbpath).unwrap();
        let (log, checkpointed): (i64, i64) = db
            .query_row("PRAGMA wal_checkpoint(PASSIVE)", [], |r| {
                Ok((r.get(1)?, r.get(2)?))
            })
            .unwrap();
        assert!(log > checkpointed);
        let destination = dir.0.join("snapshot");
        writer.backup(&destination).unwrap();
        assert_eq!(
            writer.backup(&destination).unwrap_err().code(),
            "backup_exists"
        );
        assert_eq!(count(&reader), 3);
        reader.execute_batch("COMMIT").unwrap();
        assert_eq!(count(&reader), 8);
        let mut restored = Store::open(&destination).unwrap();
        assert_eq!(state(&mut restored, &decision), before);
        assert_eq!(restored.ref_cas(CLAIM).unwrap(), receipt);
        assert_eq!(restored.ref_cas(&clear).unwrap(), cleared);

        db.execute_batch(
            "DROP TABLE event_edges; DROP TABLE event_anchors;
            DROP TABLE event_strings; DROP VIEW object_heads; DROP TABLE parents;
            UPDATE events SET kind='discarded', is_creation=0;",
        )
        .unwrap();
        writer.rebuild_indexes().unwrap();
        drop(writer);
        let mut reopened = Store::open(&dir.0).unwrap();
        assert_eq!(state(&mut reopened, &decision), before);
        assert_eq!(reopened.ref_cas(CLAIM).unwrap(), receipt);
        assert_eq!(reopened.ref_cas(&clear).unwrap(), cleared);
    }

    #[test]
    fn explicit_rollback_journal_survives_reopening_and_backup() {
        let dir = Directory::new();
        let mut store = Store::init_with_journal(&dir.0, Some(false)).unwrap();
        store.ingest(S1).unwrap();
        let first = trail_model::decode_event(S1).unwrap().revision_id;
        let mut corrected: Value = serde_json::from_slice(S1).unwrap();
        corrected["parents"] = json!([first]);
        corrected["annotations"]["core/anchors"][0]["at"]["blob"] = json!("f".repeat(40));
        let second = store
            .ingest(&serde_json::to_vec(&corrected).unwrap())
            .unwrap()
            .revision_id;
        let before = store.anchors(REPO, TARGET).unwrap();
        let rows = before.as_array().unwrap();
        assert_eq!(rows.len(), 2);
        let previous = rows
            .iter()
            .find(|row| row["evidence"]["revision_id"] == first)
            .unwrap();
        let current = rows
            .iter()
            .find(|row| row["evidence"]["revision_id"] == second)
            .unwrap();
        assert_eq!(previous["current"], false);
        assert_eq!(current["current"], true);
        assert_ne!(
            previous["anchor"]["at"]["blob"],
            current["anchor"]["at"]["blob"]
        );
        store.rebuild_indexes().unwrap();
        assert_eq!(store.anchors(REPO, TARGET).unwrap(), before);
        let expected = store.export_packet().unwrap();
        drop(store);
        // A plain init on an existing store must preserve the explicit choice.
        let store = Store::init(&dir.0).unwrap();
        let db = Connection::open(dir.0.join("trail.sqlite3")).unwrap();
        let mode: String = db
            .pragma_query_value(None, "journal_mode", |r| r.get(0))
            .unwrap();
        assert_eq!(mode, "delete");
        let destination = dir.0.join("snapshot");
        store.backup(&destination).unwrap();
        let restored = Store::open(&destination).unwrap();
        assert_eq!(restored.store_id(), store.store_id());
        assert_eq!(restored.export_packet().unwrap(), expected);
    }
}
