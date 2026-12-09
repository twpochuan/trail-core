use crate::error::StoreError;
use rusqlite::{params, Connection, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::Value;
use trail_model::{decode_event, Event};

const SCHEMA_VERSION: i64 = 1;
const SCHEMA: &str = "
    CREATE TABLE IF NOT EXISTS parents (
        child_id TEXT NOT NULL REFERENCES events(revision_id),
        parent_id TEXT NOT NULL REFERENCES events(revision_id),
        PRIMARY KEY (child_id, parent_id)
    ) WITHOUT ROWID;
    CREATE UNIQUE INDEX IF NOT EXISTS one_creation ON events(origin_store_id, object_ulid)
        WHERE is_creation=1;
    CREATE INDEX IF NOT EXISTS by_parent ON parents(parent_id, child_id);
    CREATE INDEX IF NOT EXISTS by_object ON events(origin_store_id, object_ulid, revision_id);
    CREATE VIEW IF NOT EXISTS object_heads AS
        SELECT e.* FROM events e
        WHERE NOT EXISTS (SELECT 1 FROM parents p WHERE p.parent_id=e.revision_id);
    CREATE TABLE IF NOT EXISTS event_edges (
        source TEXT NOT NULL REFERENCES events(revision_id),
        verb TEXT NOT NULL, target_origin TEXT NOT NULL, target_object TEXT NOT NULL,
        target_revision TEXT NOT NULL,
        PRIMARY KEY (source, verb, target_origin, target_object, target_revision)
    ) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS edges_to ON event_edges(target_origin, target_object, target_revision);
    CREATE TABLE IF NOT EXISTS event_strings (
        source TEXT NOT NULL REFERENCES events(revision_id),
        name TEXT NOT NULL, value TEXT NOT NULL,
        PRIMARY KEY (source, name)
    ) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS strings_by_value ON event_strings(name, value, source);
    CREATE TABLE IF NOT EXISTS event_anchors (
        source TEXT NOT NULL REFERENCES events(revision_id),
        ordinal INTEGER NOT NULL, repo TEXT NOT NULL, path TEXT NOT NULL, anchor TEXT NOT NULL,
        PRIMARY KEY (source, ordinal)
    ) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS anchors_by_path ON event_anchors(repo, path, source);
";

fn version(conn: &Connection) -> Result<i64, StoreError> {
    conn.pragma_query_value(None, "user_version", |r| r.get(0))
        .map_err(StoreError::sqlite)
}

pub(crate) fn ensure_schema(conn: &mut Connection) -> Result<(), StoreError> {
    if version(conn)? == SCHEMA_VERSION {
        return Ok(());
    }
    let tx = conn
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    match version(&tx)? {
        0 => {
            tx.execute_batch(SCHEMA).map_err(StoreError::sqlite)?;
            repopulate(&tx)?;
            tx.pragma_update(None, "user_version", SCHEMA_VERSION)
                .map_err(StoreError::sqlite)?;
        }
        SCHEMA_VERSION => {}
        _ => {
            return Err(StoreError::new(
                "unsupported_store_schema",
                "Unsupported store schema",
            ))
        }
    }
    tx.commit().map_err(StoreError::sqlite)
}

pub(crate) fn rebuild(conn: &mut Connection) -> Result<(), StoreError> {
    let tx = conn
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    tx.execute_batch(SCHEMA).map_err(StoreError::sqlite)?;
    repopulate(&tx)?;
    tx.commit().map_err(StoreError::sqlite)
}

fn repopulate(tx: &Transaction<'_>) -> Result<(), StoreError> {
    tx.execute_batch(
        "DELETE FROM event_edges; DELETE FROM event_strings;
        DELETE FROM event_anchors; DELETE FROM parents; UPDATE events SET is_creation=0;",
    )
    .map_err(StoreError::sqlite)?;
    // The cursor advances on an immutable key. Processing one body at a time
    // bounds memory and requires no ordering between a revision and its parents.
    let mut scan = tx
        .prepare(
            "SELECT revision_id, canonical FROM events
        WHERE revision_id > ?1 ORDER BY revision_id LIMIT 1",
        )
        .map_err(StoreError::sqlite)?;
    let mut metadata = tx
        .prepare(
            "UPDATE events SET origin_store_id=?2,object_ulid=?3,
        kind=?4,is_creation=?5 WHERE revision_id=?1",
        )
        .map_err(StoreError::sqlite)?;
    let mut parent = tx
        .prepare("INSERT INTO parents(child_id,parent_id) VALUES(?1,?2)")
        .map_err(StoreError::sqlite)?;
    let mut last = String::new();
    loop {
        let next: Option<(String, Vec<u8>)> = scan
            .query_row([&last], |row| Ok((row.get(0)?, row.get(1)?)))
            .optional()
            .map_err(StoreError::sqlite)?;
        let Some((id, raw)) = next else { break };
        let event =
            decode_event(&raw).map_err(|e| StoreError::new("store_database", e.to_string()))?;
        if id != event.revision_id || event.canonical != raw {
            return Err(StoreError::new(
                "store_database",
                "Stored event failed its identity check",
            ));
        }
        metadata
            .execute(params![
                id,
                event.origin_store_id,
                event.object_ulid,
                event.kind,
                event.parents.is_empty()
            ])
            .map_err(StoreError::sqlite)?;
        for p in &event.parents {
            parent.execute(params![id, p]).map_err(StoreError::sqlite)?;
        }
        index_event(tx, &event)?;
        last = id;
    }
    Ok(())
}

pub(crate) fn index_event(tx: &Transaction<'_>, event: &Event) -> Result<(), StoreError> {
    let body: Value = serde_json::from_slice(&event.canonical)
        .map_err(|e| StoreError::new("store_database", e.to_string()))?;
    let invalid = || StoreError::new("store_database", "Invalid admitted event shape");
    let edges = body["edges"].as_array().ok_or_else(invalid)?;
    let annotations = body["annotations"].as_object().ok_or_else(invalid)?;
    let id = &event.revision_id;
    let mut edge = tx
        .prepare_cached("INSERT INTO event_edges VALUES (?1,?2,?3,?4,?5)")
        .map_err(StoreError::sqlite)?;
    for e in edges {
        let to = &e["to"];
        edge.execute(params![
            id,
            e["verb"].as_str(),
            to["origin_store_id"].as_str(),
            to["object_ulid"].as_str(),
            to["revision_id"].as_str()
        ])
        .map_err(StoreError::sqlite)?;
    }
    let mut string = tx
        .prepare_cached("INSERT INTO event_strings VALUES (?1,?2,?3)")
        .map_err(StoreError::sqlite)?;
    for (name, value) in annotations {
        if let Some(text) = value.as_str() {
            string
                .execute(params![id, name, text])
                .map_err(StoreError::sqlite)?;
        }
    }
    let mut anchor = tx
        .prepare_cached("INSERT INTO event_anchors VALUES (?1,?2,?3,?4,?5)")
        .map_err(StoreError::sqlite)?;
    if let Some(all) = annotations.get("core/anchors").and_then(Value::as_array) {
        for (ordinal, a) in all.iter().enumerate() {
            let target = &a["target"];
            if target["scheme"] == "git-path" {
                anchor
                    .execute(params![
                        id,
                        ordinal as i64,
                        target["repo"].as_str(),
                        target["path"].as_str(),
                        a.to_string()
                    ])
                    .map_err(StoreError::sqlite)?;
            }
        }
    }
    Ok(())
}
