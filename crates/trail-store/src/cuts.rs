//! Explicit local captures. Keep one entry per retained revision and one
//! boundary per distinct capture. Never infer an order between imports.
use crate::error::StoreError;
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

const SCHEMA: &str = "
    CREATE TABLE read_members (
        position INTEGER PRIMARY KEY CHECK(position > 0),
        revision_id TEXT NOT NULL UNIQUE REFERENCES events(revision_id)
    );
    CREATE TABLE read_cuts (
        boundary INTEGER PRIMARY KEY CHECK(boundary >= 0),
        token TEXT NOT NULL UNIQUE
    );";

pub(crate) fn damaged() -> StoreError {
    StoreError::new(
        "damaged_history",
        "Retained event cuts are inconsistent. Restore a verified backup",
    )
}

fn installed(db: &Connection) -> Result<bool, StoreError> {
    let count: u32 = db.query_row(
        "SELECT count(*) FROM sqlite_schema WHERE type='table' AND name IN ('read_members','read_cuts')",
        [], |r| r.get(0)).map_err(StoreError::sqlite)?;
    match count {
        0 => Ok(false),
        2 => Ok(true),
        _ => Err(damaged()),
    }
}

// Bind each boundary to the authority, its predecessor and the newly
// visible IDs in stored order. Two descendants of a backup can have the
// same number of records, even the same last ID, and different histories.
fn token(
    db: &Connection,
    authority: &str,
    previous: &str,
    start: i64,
    end: i64,
) -> Result<String, StoreError> {
    let mut hash = Sha256::new();
    hash.update(b"trail-core/cut/1\0");
    hash.update(authority);
    hash.update(previous);
    hash.update(end.to_be_bytes());
    let mut stmt = db.prepare_cached(
        "SELECT revision_id FROM read_members WHERE position>?1 AND position<=?2 ORDER BY position"
    ).map_err(StoreError::sqlite)?;
    let mut rows = stmt.query([start, end]).map_err(StoreError::sqlite)?;
    let mut count = 0;
    while let Some(row) = rows.next().map_err(StoreError::sqlite)? {
        let id: String = row.get(0).map_err(StoreError::sqlite)?;
        hash.update(id);
        count += 1;
    }
    if count != end - start {
        return Err(damaged());
    }
    Ok(format!("cut1:{:x}", hash.finalize()))
}

fn latest(db: &Connection) -> Result<(i64, String), StoreError> {
    let (end, id, count, last): (i64, String, i64, i64) = db
        .query_row(
            "SELECT boundary, token, (SELECT count(*) FROM read_members),
         (SELECT coalesce(max(position),0) FROM read_members)
         FROM read_cuts ORDER BY boundary DESC LIMIT 1",
            [],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        )
        .optional()
        .map_err(StoreError::sqlite)?
        .ok_or_else(damaged)?;
    if count != end || last != end {
        return Err(damaged());
    }
    Ok((end, id))
}

pub(crate) fn capture(db: &mut Connection, authority: &str) -> Result<Value, StoreError> {
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    let (start, previous) = if installed(&tx)? {
        latest(&tx)?
    } else {
        tx.execute_batch(SCHEMA).map_err(StoreError::sqlite)?;
        (0, String::new())
    };
    // Discover additions once per capture. An older schema-1 writer need
    // not maintain these tables. A retry with no additions reuses the cut.
    let added = tx
        .execute(
            "INSERT INTO read_members(revision_id)
         SELECT e.revision_id FROM events e
         WHERE NOT EXISTS (SELECT 1 FROM read_members m WHERE m.revision_id=e.revision_id)
         ORDER BY e.revision_id",
            [],
        )
        .map_err(StoreError::sqlite)?;
    let end = start + added as i64;
    let id = if added == 0 && !previous.is_empty() {
        previous
    } else {
        let id = token(&tx, authority, &previous, start, end)?;
        tx.execute(
            "INSERT INTO read_cuts(boundary,token) VALUES(?1,?2)",
            params![end, id],
        )
        .map_err(StoreError::sqlite)?;
        id
    };
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(json!({"cut":id,"events":end}))
}

pub(crate) fn interval(
    db: &Connection,
    since: Option<&str>,
    cut: &str,
) -> Result<(i64, i64), StoreError> {
    let unavailable =
        || StoreError::new("cut_unavailable", "Start a fresh read from a retained cut");
    if !installed(db)? {
        return Err(unavailable());
    }
    let boundary = |id: &str| {
        db.query_row("SELECT boundary FROM read_cuts WHERE token=?1", [id], |r| {
            r.get::<_, i64>(0)
        })
        .optional()
        .map_err(StoreError::sqlite)?
        .ok_or_else(unavailable)
    };
    let start = since.map(boundary).transpose()?.unwrap_or(0);
    let end = boundary(cut)?;
    if start > end {
        return Err(StoreError::new(
            "invalid_interval",
            "The starting cut follows the requested end",
        ));
    }
    check_position(db, start)?;
    check_position(db, end)?;
    Ok((start, end))
}

// A saved key used for seeking must still exist. Counting the entire
// membership table on every page would make repeated small reads quadratic.
pub(crate) fn check_position(db: &Connection, position: i64) -> Result<(), StoreError> {
    if position > 0
        && !db
            .query_row(
                "SELECT EXISTS (SELECT 1 FROM read_members WHERE position=?1)",
                [position],
                |r| r.get::<_, bool>(0),
            )
            .map_err(StoreError::sqlite)?
    {
        return Err(damaged());
    }
    Ok(())
}

// Missing membership cannot be reconstructed from the final event graph.
pub(crate) fn verify(db: &Connection, authority: &str) -> Result<(), StoreError> {
    if !installed(db)? {
        return Ok(());
    }
    latest(db)?;
    let mut stmt = db
        .prepare("SELECT boundary, token FROM read_cuts ORDER BY boundary")
        .map_err(StoreError::sqlite)?;
    let mut rows = stmt.query([]).map_err(StoreError::sqlite)?;
    let mut start = 0;
    let mut previous = String::new();
    while let Some(row) = rows.next().map_err(StoreError::sqlite)? {
        let end: i64 = row.get(0).map_err(StoreError::sqlite)?;
        let id: String = row.get(1).map_err(StoreError::sqlite)?;
        if token(db, authority, &previous, start, end)? != id {
            return Err(damaged());
        }
        start = end;
        previous = id;
    }
    Ok(())
}
