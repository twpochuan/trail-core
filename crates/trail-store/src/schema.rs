use crate::{error::StoreError, projections, refs};
use rusqlite::{Connection, TransactionBehavior};

const SCHEMA_VERSION: i64 = 1;
pub(crate) const SCHEMA: &str = "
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

pub(crate) fn current_schema(db: &Connection) -> Result<bool, StoreError> {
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

pub(crate) fn authority(db: &Connection) -> Result<String, StoreError> {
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
pub(crate) fn initialize(
    db: &mut Connection,
    create: bool,
    wal: Option<bool>,
) -> Result<bool, StoreError> {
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
        journal(db, wal.unwrap_or(true))?;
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

pub(crate) fn journal(db: &Connection, wal: bool) -> Result<(), StoreError> {
    let (statement, expected) = if wal {
        ("PRAGMA journal_mode=WAL", "wal")
    } else {
        ("PRAGMA journal_mode=DELETE", "delete")
    };
    let actual: String = db
        .query_row(statement, [], |r| r.get(0))
        .map_err(StoreError::sqlite)?;
    if actual == expected {
        Ok(())
    } else {
        Err(StoreError::new(
            "journal_unavailable",
            format!("SQLite selected {actual}, requested {expected}"),
        ))
    }
}

pub(crate) fn load(
    connection: &mut Connection,
    create: bool,
    wal: Option<bool>,
) -> Result<String, StoreError> {
    let fresh = initialize(connection, create, wal)?;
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
            "Missing durable store tables. Restore a verified backup",
        ));
    }
    let store_id = authority(connection)?;
    if let Some(wal) = wal.filter(|_| !fresh) {
        journal(connection, wal)?;
    }
    Ok(store_id)
}
