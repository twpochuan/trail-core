use crate::error::StoreError;
use rusqlite::{params, types::Type, Connection, Params, Row, Transaction};
use serde_json::{json, Value};

fn select(
    db: &Connection,
    sql: &str,
    args: impl Params,
    read: impl FnMut(&Row<'_>) -> rusqlite::Result<Value>,
) -> Result<Vec<Value>, StoreError> {
    let mut stmt = db.prepare_cached(sql).map_err(StoreError::sqlite)?;
    let rows = stmt.query_map(args, read).map_err(StoreError::sqlite)?;
    rows.collect::<rusqlite::Result<_>>()
        .map_err(StoreError::sqlite)
}

fn coordinate(row: &Row<'_>, start: usize) -> rusqlite::Result<Value> {
    Ok(json!({
        "origin_store_id": row.get::<_,String>(start)?,
        "object_ulid": row.get::<_,String>(start+1)?,
        "revision_id": row.get::<_,String>(start+2)?
    }))
}

fn body(bytes: Option<Vec<u8>>, column: usize) -> rusqlite::Result<Value> {
    match bytes {
        Some(raw) => serde_json::from_slice(&raw).map_err(|e| {
            rusqlite::Error::FromSqlConversionFailure(column, Type::Blob, Box::new(e))
        }),
        None => Ok(Value::Null),
    }
}

fn record(row: &Row<'_>) -> rusqlite::Result<Value> {
    Ok(json!({"coordinate": coordinate(row,0)?, "body": body(row.get(3)?,3)?}))
}

pub(crate) fn heads(db: &Connection, origin: &str, object: &str) -> Result<Value, StoreError> {
    select(
        db,
        "SELECT origin_store_id,object_ulid,revision_id FROM object_heads
        WHERE origin_store_id=?1 AND object_ulid=?2 ORDER BY revision_id",
        params![origin, object],
        |r| coordinate(r, 0),
    )
    .map(Value::Array)
}

pub(crate) fn aliases(db: &Connection, key: &str, value: &str) -> Result<Value, StoreError> {
    let objects = select(
        db,
        "SELECT DISTINCT h.origin_store_id,h.object_ulid
        FROM event_strings s JOIN object_heads h ON h.revision_id=s.source
        WHERE s.name=?1 AND s.value=?2 ORDER BY h.origin_store_id,h.object_ulid",
        params![key, value],
        |r| {
            Ok(json!({
                "origin_store_id":r.get::<_,String>(0)?, "object_ulid":r.get::<_,String>(1)?
            }))
        },
    )?;
    Ok(json!({"objects":objects}))
}

pub(crate) fn incoming(
    db: &Connection,
    origin: &str,
    object: &str,
    rev: &str,
) -> Result<Value, StoreError> {
    let to = json!({"origin_store_id":origin,"object_ulid":object,"revision_id":rev});
    select(
        db,
        "SELECT e.origin_store_id,e.object_ulid,e.revision_id,x.verb,
            NOT EXISTS (SELECT 1 FROM parents p WHERE p.parent_id=e.revision_id)
        FROM event_edges x JOIN events e ON e.revision_id=x.source
        WHERE x.target_origin=?1 AND x.target_object=?2 AND x.target_revision=?3
        ORDER BY e.origin_store_id,e.object_ulid,e.revision_id,x.verb",
        params![origin, object, rev],
        |r| {
            Ok(json!({
                "source":coordinate(r,0)?, "verb":r.get::<_,String>(3)?, "to":to,
                "current":r.get::<_,bool>(4)?
            }))
        },
    )
    .map(Value::Array)
}

fn check_path(path: &str) -> Result<(), StoreError> {
    if !trail_model::valid_git_path(path) {
        return Err(StoreError::new(
            "invalid_path",
            "Expected a root-relative Git path",
        ));
    }
    Ok(())
}

pub(crate) fn anchors(db: &Connection, repo: &str, path: &str) -> Result<Value, StoreError> {
    check_path(path)?;
    select(db,"SELECT e.origin_store_id,e.object_ulid,e.revision_id,a.anchor,
            NOT EXISTS (SELECT 1 FROM parents p WHERE p.parent_id=e.revision_id)
        FROM event_anchors a JOIN events e ON e.revision_id=a.source
        WHERE a.repo=?1 AND a.path=?2 ORDER BY e.origin_store_id,e.object_ulid,e.revision_id,a.ordinal",
        params![repo,path], |r| {
            let raw: String = r.get(3)?;
            let anchor: Value=serde_json::from_str(&raw).map_err(|e|
                rusqlite::Error::FromSqlConversionFailure(3,Type::Text,Box::new(e)))?;
            Ok(json!({"evidence":coordinate(r,0)?,"anchor":anchor,"current":r.get::<_,bool>(4)?}))
        }).map(Value::Array)
}

fn reports(tx: Transaction<'_>, rows: Vec<Value>) -> Result<Value, StoreError> {
    let mut result = Vec::with_capacity(rows.len());
    for head in rows {
        let key = &head["coordinate"];
        let rev = key["revision_id"].as_str();
        let citations=select(&tx,"SELECT x.target_origin,x.target_object,x.target_revision,e.canonical
            FROM event_edges x LEFT JOIN events e ON e.revision_id=x.target_revision
                AND e.origin_store_id=x.target_origin AND e.object_ulid=x.target_object
            WHERE x.source=?1 AND x.verb='cites' ORDER BY x.target_origin,x.target_object,x.target_revision",
            [rev],record)?;
        let reviews = select(
            &tx,
            "SELECT h.origin_store_id,h.object_ulid,h.revision_id,h.canonical,x.verb
            FROM event_edges x JOIN object_heads h ON h.revision_id=x.source
            WHERE x.target_origin=?1 AND x.target_object=?2 AND x.target_revision=?3
                AND x.verb IN ('contradicts','verifies')
            ORDER BY h.origin_store_id,h.object_ulid,h.revision_id,x.verb",
            params![
                key["origin_store_id"].as_str(),
                key["object_ulid"].as_str(),
                rev
            ],
            |r| {
                let mut review = record(r)?;
                review["verb"] = Value::String(r.get(4)?);
                Ok(review)
            },
        )?;
        result.push(json!({"head":head,"citations":citations,"reviews":reviews}));
    }
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(Value::Array(result))
}

pub(crate) fn brief_for_object(
    db: &mut Connection,
    origin: &str,
    object: &str,
) -> Result<Value, StoreError> {
    let tx = db.transaction().map_err(StoreError::sqlite)?;
    let rows = select(
        &tx,
        "SELECT origin_store_id,object_ulid,revision_id,canonical FROM object_heads
        WHERE origin_store_id=?1 AND object_ulid=?2 ORDER BY revision_id",
        params![origin, object],
        record,
    )?;
    reports(tx, rows)
}

pub(crate) fn brief_for_path(
    db: &mut Connection,
    repo: &str,
    path: &str,
) -> Result<Value, StoreError> {
    check_path(path)?;
    let tx = db.transaction().map_err(StoreError::sqlite)?;
    let rows=select(&tx,"WITH evidence AS (
            SELECT DISTINCT e.revision_id,e.origin_store_id,e.object_ulid FROM event_anchors a
            JOIN events e ON e.revision_id=a.source WHERE a.repo=?1 AND a.path=?2
        ), reporting AS (
            SELECT revision_id FROM evidence UNION
            SELECT x.source FROM evidence e JOIN event_edges x
                ON x.target_revision=e.revision_id AND x.target_origin=e.origin_store_id
                AND x.target_object=e.object_ulid WHERE x.verb='cites'
        )
        SELECT h.origin_store_id,h.object_ulid,h.revision_id,h.canonical FROM reporting r
        JOIN object_heads h ON h.revision_id=r.revision_id ORDER BY h.origin_store_id,h.object_ulid,h.revision_id",
        params![repo,path],record)?;
    reports(tx, rows)
}
