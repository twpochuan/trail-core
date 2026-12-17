//! Replay durable records without consulting the source store's lookup tables.
use crate::{cuts, error::StoreError, events, projections, refs, schema};
use rusqlite::{Connection, Transaction};
use serde_json::{json, Value};
use trail_model::{decode_event, parse_json};

fn damaged(reason: &str) -> StoreError {
    StoreError::new(
        "damaged_history",
        format!("{reason}. Restore a verified backup"),
    )
}

fn replay_error(error: StoreError) -> StoreError {
    match error.code() {
        "store_busy" | "store_io" | "store_permission_denied" | "store_database" => error,
        code => damaged(code),
    }
}

fn replay_events(source: &Connection, replay: &mut Connection) -> Result<usize, StoreError> {
    let mut query = source
        .prepare("SELECT revision_id, canonical FROM events")
        .map_err(StoreError::sqlite)?;
    let mut rows = query.query([]).map_err(StoreError::sqlite)?;
    let mut batch = Vec::new();
    while let Some(row) = rows.next().map_err(StoreError::sqlite)? {
        let id: String = row.get(0).map_err(StoreError::sqlite)?;
        let raw: Vec<u8> = row.get(1).map_err(StoreError::sqlite)?;
        let event = decode_event(&raw).map_err(|_| damaged("Invalid event body"))?;
        if event.canonical != raw || event.revision_id != id {
            return Err(damaged("Event identity mismatch"));
        }
        batch.push(event);
    }
    events::admit_batch(replay, &batch).map_err(replay_error)
}

fn replay_receipts(source: &Connection, replay: &mut Connection) -> Result<usize, StoreError> {
    // Sorting by generation interleaves independent keys but preserves each key's history.
    let mut query = source.prepare(
        "SELECT intent,reply FROM ref_receipts
         ORDER BY CASE WHEN json_valid(intent) THEN json_extract(intent,'$.expected_generation') END"
    ).map_err(StoreError::sqlite)?;
    let mut rows = query.query([]).map_err(StoreError::sqlite)?;
    let mut count = 0;
    while let Some(row) = rows.next().map_err(StoreError::sqlite)? {
        let intent: String = row.get(0).map_err(StoreError::sqlite)?;
        let reply: String = row.get(1).map_err(StoreError::sqlite)?;
        if refs::cas(replay, intent.as_bytes()).map_err(replay_error)?
            != parse_json(reply.as_bytes()).map_err(|_| damaged("Invalid reply"))?
        {
            return Err(damaged("Receipt mismatch"));
        }
        count += 1;
    }
    // Compare the keys and canonical intents produced by CAS itself.
    if !equal(
        source,
        replay,
        "SELECT caller,request_id,intent FROM ref_receipts ORDER BY caller,request_id",
    )
    .map_err(StoreError::sqlite)?
    {
        return Err(damaged("Receipt identity or intent mismatch"));
    }
    Ok(count)
}

// Each SELECT has a unique sort key. Compare typed values without serializing rows.
fn equal(left: &Connection, right: &Connection, sql: &str) -> rusqlite::Result<bool> {
    let mut a = left.prepare(sql)?;
    let mut b = right.prepare(sql)?;
    let columns = b.column_count();
    if a.column_count() != columns {
        return Ok(false);
    }
    let mut a = a.query([])?;
    let mut b = b.query([])?;
    loop {
        match (a.next()?, b.next()?) {
            (None, None) => return Ok(true),
            (Some(x), Some(y)) => {
                for i in 0..columns {
                    if x.get_ref(i)? != y.get_ref(i)? {
                        return Ok(false);
                    }
                }
            }
            _ => return Ok(false),
        }
    }
}

pub(crate) fn verify(db: &Transaction<'_>, rebuild: bool) -> Result<Value, StoreError> {
    let store_id = schema::authority(db)?;
    let mut replay = Connection::open_in_memory().map_err(StoreError::sqlite)?;
    schema::create_current(&replay)?;
    let events = replay_events(db, &mut replay).map_err(|e| e.context("Event history"))?;
    let receipts = replay_receipts(db, &mut replay).map_err(|e| e.context("Ref receipts"))?;
    if !equal(db, &replay, "SELECT * FROM refs ORDER BY ref_key").map_err(StoreError::sqlite)? {
        return Err(damaged("Local refs disagree with accepted receipts"));
    }
    let refs: usize = db
        .query_row("SELECT count(*) FROM refs", [], |r| r.get(0))
        .map_err(StoreError::sqlite)?;
    // A missing leaf can leave a replayable prefix and orphaned lookups.
    // Check those references while the evidence still exists.
    schema::check_sources(db)?;
    if rebuild {
        projections::rebuild(db)?;
    }
    check_sqlite(db)?;
    check_lookups(db, &replay)?;
    cuts::verify(db, &store_id)?;
    Ok(json!({"code":"ok","store_id":store_id,"events":events,"refs":refs,"receipts":receipts}))
}

fn check_sqlite(db: &Connection) -> Result<(), StoreError> {
    let mut diagnostics = Vec::new();
    db.pragma_query(None, "integrity_check", |row| {
        diagnostics.push(row.get::<_, String>(0)?);
        Ok(())
    })
    .map_err(|e| StoreError::sqlite(e).context("SQLite integrity"))?;
    if diagnostics != ["ok"] {
        return Err(StoreError::new(
            "sqlite_integrity_error",
            format!(
                "Isolate the store for inspection. {}",
                diagnostics.join("\n")
            ),
        ));
    }
    Ok(())
}

fn check_lookups(db: &Connection, replay: &Connection) -> Result<(), StoreError> {
    for (name, sql) in [
            ("events", "SELECT revision_id,origin_store_id,object_ulid,kind,is_creation FROM events ORDER BY 1"),
            ("parents", "SELECT * FROM parents ORDER BY 1,2"),
            ("object_heads", "SELECT * FROM object_heads ORDER BY revision_id"),
            ("event_edges", "SELECT * FROM event_edges ORDER BY 1,2,3,4,5"),
            ("event_strings", "SELECT * FROM event_strings ORDER BY 1,2"),
            ("event_anchors", "SELECT * FROM event_anchors ORDER BY 1,2"),
            ("indexes", "SELECT name FROM sqlite_schema WHERE type='index' AND name IN ('one_creation','by_parent','by_object','edges_to','strings_by_value','anchors_by_path') ORDER BY name"),
        ] {
            let exists = name == "indexes" || db.query_row(
                "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE name=?1)", [name], |r| r.get(0)
            ).map_err(StoreError::sqlite)?;
            if !exists || !equal(db, replay, sql).map_err(|e| StoreError::sqlite(e).context(name))? {
                return Err(StoreError::new("index_mismatch",
                    format!("Verified history differs from {name}. Run store rebuild")));
            }
        }
    Ok(())
}
