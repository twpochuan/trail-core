use crate::error::StoreError;
use rusqlite::{params, Connection, OptionalExtension, Transaction, TransactionBehavior};
use std::collections::HashSet;
use trail_model::{decode_event, Event};

/// Permanent object key and immutable revision ID of an admitted event.
#[derive(Debug, PartialEq, Eq)]
pub struct StoredRevision {
    pub origin_store_id: String,
    pub object_ulid: String,
    pub revision_id: String,
}

pub(crate) fn ingest(
    connection: &mut Connection,
    raw: &[u8],
) -> Result<StoredRevision, StoreError> {
    let event =
        decode_event(raw).map_err(|error| StoreError::new(error.code(), error.to_string()))?;
    let tx = connection
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    let existing: Option<Vec<u8>> = tx
        .query_row(
            "SELECT canonical FROM events WHERE revision_id = ?1",
            [&event.revision_id],
            |row| row.get(0),
        )
        .optional()
        .map_err(StoreError::sqlite)?;
    match existing {
        Some(bytes) if bytes != event.canonical => {
            return Err(StoreError::new(
                "digest_conflict",
                "Different canonical bytes share a revision ID",
            ));
        }
        Some(_) => {}
        None => insert_new(&tx, &event)?,
    }
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(StoredRevision {
        origin_store_id: event.origin_store_id,
        object_ulid: event.object_ulid,
        revision_id: event.revision_id,
    })
}

fn insert_new(tx: &Transaction<'_>, event: &Event) -> Result<(), StoreError> {
    if event.parents.is_empty() {
        let has_root: bool = tx
            .query_row(
                "SELECT EXISTS (SELECT 1 FROM events
             WHERE origin_store_id = ?1 AND object_ulid = ?2 AND is_creation = 1)",
                params![event.origin_store_id, event.object_ulid],
                |row| row.get(0),
            )
            .map_err(StoreError::sqlite)?;
        if has_root {
            return Err(StoreError::new(
                "origin_conflict",
                "Object already has a different creation",
            ));
        }
    } else {
        check_parents(tx, event)?;
    }
    tx.execute(
        "INSERT INTO events(revision_id, origin_store_id, object_ulid, kind, is_creation, canonical)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
        params![event.revision_id, event.origin_store_id, event.object_ulid, event.kind,
                event.parents.is_empty(), event.canonical],
    ).map_err(StoreError::sqlite)?;
    let mut insert_parent = tx
        .prepare("INSERT INTO parents(child_id, parent_id) VALUES (?1, ?2)")
        .map_err(StoreError::sqlite)?;
    for parent in &event.parents {
        insert_parent
            .execute(params![event.revision_id, parent])
            .map_err(StoreError::sqlite)?;
    }
    Ok(())
}

fn check_parents(tx: &Transaction<'_>, event: &Event) -> Result<(), StoreError> {
    // The candidate is new and all stored arcs point to previously admitted revisions.
    // For a single incoming event the only possible new cycle is a self-parent.
    if event.parents.contains(&event.revision_id) {
        return Err(StoreError::new(
            "ancestry_cycle",
            "Revision lists itself as a parent",
        ));
    }
    let mut lookup = tx
        .prepare("SELECT origin_store_id, object_ulid, kind FROM events WHERE revision_id = ?1")
        .map_err(StoreError::sqlite)?;
    for parent in &event.parents {
        let (origin, object, kind): (String, String, String) = lookup
            .query_row([parent], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))
            .optional()
            .map_err(StoreError::sqlite)?
            .ok_or_else(|| {
                StoreError::new("missing_parent", format!("Parent {parent} is unavailable"))
            })?;
        if origin != event.origin_store_id || object != event.object_ulid {
            return Err(StoreError::new(
                "cross_object_parent",
                "Parent belongs to a different object",
            ));
        }
        if kind != event.kind {
            return Err(StoreError::new(
                "kind_mismatch",
                "Revision changes the object's kind",
            ));
        }
    }
    if event.parents.len() > 1 {
        let ancestors = strict_ancestors(tx, &event.parents)?;
        check_antichain(&event.parents, &ancestors)?;
    }
    Ok(())
}

fn strict_ancestors(
    tx: &Transaction<'_>,
    parents: &[String],
) -> Result<HashSet<String>, StoreError> {
    // UNION visits each older revision once, even across a sequence of diamond merges.
    let mut query = tx
        .prepare(
            "WITH RECURSIVE ancestors(id) AS (
             SELECT parent_id FROM parents WHERE child_id IN (SELECT value FROM json_each(?1))
             UNION
             SELECT p.parent_id FROM parents p JOIN ancestors a ON p.child_id = a.id
         ) SELECT id FROM ancestors",
        )
        .map_err(StoreError::sqlite)?;
    let ids = serde_json::to_string(parents)
        .map_err(|error| StoreError::new("store_database", error.to_string()))?;
    let rows = query
        .query_map([ids], |row| row.get(0))
        .map_err(StoreError::sqlite)?;
    rows.collect::<Result<_, _>>().map_err(StoreError::sqlite)
}

fn check_antichain(
    parents: &[String],
    strict_ancestors: &HashSet<String>,
) -> Result<(), StoreError> {
    if parents.iter().any(|id| strict_ancestors.contains(id)) {
        return Err(StoreError::new(
            "related_merge_parents",
            "One merge parent is an ancestor of another",
        ));
    }
    Ok(())
}

pub(crate) fn get(
    connection: &Connection,
    origin: &str,
    object: &str,
    revision: &str,
) -> Result<Vec<u8>, StoreError> {
    connection.query_row(
        "SELECT canonical FROM events WHERE origin_store_id = ?1 AND object_ulid = ?2 AND revision_id = ?3",
        params![origin, object, revision], |row| row.get(0),
    ).optional().map_err(StoreError::sqlite)?
      .ok_or_else(|| StoreError::new("revision_not_found", "No revision exists at this coordinate"))
}

pub(crate) fn has_coordinate(
    connection: &Connection,
    origin: &str,
    object: &str,
    revision: &str,
) -> Result<bool, StoreError> {
    connection.query_row(
        "SELECT EXISTS (SELECT 1 FROM events WHERE origin_store_id = ?1 AND object_ulid = ?2 AND revision_id = ?3)",
        params![origin, object, revision], |row| row.get(0),
    ).map_err(StoreError::sqlite)
}
