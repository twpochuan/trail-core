use crate::error::StoreError;
use crate::projections;
use rusqlite::{params, Connection, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use trail_model::{decode_packet, parse_json, Event, PACKET_FORMAT};

pub(crate) fn ingest(
    connection: &mut Connection,
    event: Event,
) -> Result<trail_model::Coordinate, StoreError> {
    let tx = connection
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    admit_one(&tx, &event)?;
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(trail_model::Coordinate {
        origin_store_id: event.origin_store_id,
        object_ulid: event.object_ulid,
        revision_id: event.revision_id,
    })
}

/// The return value counts novel events actually committed to this authority.
pub(crate) fn import_packet(connection: &mut Connection, raw: &[u8]) -> Result<usize, StoreError> {
    let events = decode_packet(raw)?;
    admit_batch(connection, &events)
}

pub(crate) fn admit_batch(
    connection: &mut Connection,
    events: &[Event],
) -> Result<usize, StoreError> {
    let order = packet_order(events)?;
    let tx = connection
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    let mut inserted = 0;
    for i in order {
        inserted += usize::from(admit_one(&tx, &events[i])?);
    }
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(inserted)
}

/// A single ordered SELECT observes one SQLite snapshot through the last row.
pub(crate) fn export_packet(connection: &Connection) -> Result<Value, StoreError> {
    let mut query = connection
        .prepare("SELECT revision_id, canonical FROM events ORDER BY revision_id")
        .map_err(StoreError::sqlite)?;
    let mut rows = query.query([]).map_err(StoreError::sqlite)?;
    let mut records = Vec::new();
    while let Some(row) = rows.next().map_err(StoreError::sqlite)? {
        let id: String = row.get(0).map_err(StoreError::sqlite)?;
        let bytes: Vec<u8> = row.get(1).map_err(StoreError::sqlite)?;
        let body: Value =
            parse_json(&bytes).map_err(|err| StoreError::new("store_database", err.to_string()))?;
        records.push(json!({"revision_id": id, "body": body}));
    }
    Ok(json!({"format": PACKET_FORMAT, "events": records}))
}

// Dependencies outside the packet are checked against the store inside the writer transaction.
fn packet_order(events: &[Event]) -> Result<Vec<usize>, StoreError> {
    let mut first_by_id: HashMap<&str, usize> = HashMap::with_capacity(events.len());
    let mut unique = Vec::new();
    for (i, event) in events.iter().enumerate() {
        if let Some(&other) = first_by_id.get(event.revision_id.as_str()) {
            identical_or_conflict(&events[other].canonical, &event.canonical)?;
        } else {
            first_by_id.insert(&event.revision_id, i);
            unique.push(i);
        }
    }
    let mut children = vec![Vec::new(); events.len()];
    let mut dependencies = vec![0usize; events.len()];
    let mut ready = Vec::new();
    for &i in &unique {
        for parent in &events[i].parents {
            if let Some(&j) = first_by_id.get(parent.as_str()) {
                children[j].push(i);
                dependencies[i] += 1;
            }
        }
        if dependencies[i] == 0 {
            ready.push(i);
        }
    }
    let mut order = Vec::with_capacity(unique.len());
    while let Some(i) = ready.pop() {
        order.push(i);
        for &child in &children[i] {
            dependencies[child] -= 1;
            if dependencies[child] == 0 {
                ready.push(child);
            }
        }
    }
    if order.len() != unique.len() {
        return Err(StoreError::new(
            "ancestry_cycle",
            "Packet contains a parent cycle",
        ));
    }
    Ok(order)
}

fn identical_or_conflict(stored: &[u8], incoming: &[u8]) -> Result<(), StoreError> {
    if stored != incoming {
        return Err(StoreError::new(
            "digest_conflict",
            "Different verified canonical bytes share a revision ID",
        ));
    }
    Ok(())
}

fn admit_one(tx: &Transaction<'_>, event: &Event) -> Result<bool, StoreError> {
    let existing: Option<Vec<u8>> = tx
        .query_row(
            "SELECT canonical FROM events WHERE revision_id = ?1",
            [&event.revision_id],
            |row| row.get(0),
        )
        .optional()
        .map_err(StoreError::sqlite)?;
    if let Some(bytes) = existing {
        identical_or_conflict(&bytes, &event.canonical)?;
        return Ok(false);
    }
    insert_new(tx, event)?;
    Ok(true)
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
    projections::index_event(tx, event)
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
        let ancestors = ancestors_for_merge_check(tx, &event.parents)?;
        check_antichain(&event.parents, &ancestors)?;
    }
    Ok(())
}

fn ancestors_for_merge_check(
    tx: &Transaction<'_>,
    parents: &[String],
) -> Result<HashSet<String>, StoreError> {
    // A strict ancestor must already have a child. If every candidate is
    // a head, no pair can be related and no ancestry walk is necessary.
    // UNION visits each older revision once, even across a sequence of diamond merges.
    let mut query = tx
        .prepare(
            "WITH RECURSIVE candidates(id) AS (SELECT value FROM json_each(?1)),
         ancestors(id) AS (
             SELECT parent_id FROM parents WHERE child_id IN candidates
                 AND EXISTS (SELECT 1 FROM parents WHERE parent_id IN candidates)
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

#[cfg(test)]
mod tests {
    use super::*;

    // Test the inner decision with supplied identities. A wire-level SHA-256 collision
    // or cyclic pair of content hashes cannot be manufactured as a normal fixture.
    fn verified(id: &str, parents: &[&str], bytes: &[u8]) -> Event {
        Event {
            origin_store_id: String::new(),
            object_ulid: String::new(),
            kind: String::new(),
            revision_id: id.to_owned(),
            parents: parents.iter().map(|p| (*p).to_owned()).collect(),
            canonical: bytes.to_vec(),
            edges: Vec::new(),
            annotations: Default::default(),
        }
    }

    #[test]
    fn packet_order_rejects_cycles_and_conflicting_verified_bytes() {
        let cycles = [
            verified("left", &["right"], b"a"),
            verified("right", &["left"], b"b"),
        ];
        assert_eq!(packet_order(&cycles).unwrap_err().code(), "ancestry_cycle");
        let collision = [verified("same", &[], b"a"), verified("same", &[], b"b")];
        assert_eq!(
            packet_order(&collision).unwrap_err().code(),
            "digest_conflict"
        );
    }
}
