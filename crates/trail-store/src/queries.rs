use crate::error::StoreError;
use rusqlite::{params, types::Type, Connection, Params, Row, Transaction};
use serde_json::{json, Value};
use std::collections::{btree_map::Entry, BTreeMap};
use trail_model::{parse_json, Coordinate, GitAnchor, WireError};

/// One store snapshot. The anchor index contains each resolved revision once.
#[derive(Debug, PartialEq, Eq)]
pub struct BriefFacts {
    pub heads: Vec<HeadFacts>,
    pub anchors: BTreeMap<String, Vec<GitAnchor>>,
}

#[derive(Debug, PartialEq, Eq)]
pub struct HeadFacts {
    pub head: Coordinate,
    pub citations: Vec<Coordinate>,
    pub unresolved: Vec<Coordinate>,
    pub reviews: Vec<Review>,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Review {
    pub coordinate: Coordinate,
    pub verb: String,
    pub author: Value,
    pub text: String,
}

fn select<T>(
    db: &Connection,
    sql: &str,
    args: impl Params,
    read: impl FnMut(&Row<'_>) -> rusqlite::Result<T>,
) -> Result<Vec<T>, StoreError> {
    let mut stmt = db.prepare_cached(sql).map_err(StoreError::sqlite)?;
    let rows = stmt.query_map(args, read).map_err(StoreError::sqlite)?;
    rows.collect::<rusqlite::Result<_>>()
        .map_err(StoreError::sqlite)
}

fn stored_value(row: &Row<'_>, column: usize) -> rusqlite::Result<Value> {
    let raw = row.get_ref(column)?;
    parse_json(raw.as_bytes()?).map_err(|e| {
        rusqlite::Error::FromSqlConversionFailure(column, raw.data_type(), Box::new(e))
    })
}

fn coordinate(row: &Row<'_>) -> rusqlite::Result<Coordinate> {
    Ok(Coordinate {
        origin_store_id: row.get(0)?,
        object_ulid: row.get(1)?,
        revision_id: row.get(2)?,
    })
}

pub(crate) fn heads(db: &Connection, origin: &str, object: &str) -> Result<Value, StoreError> {
    select(
        db,
        "SELECT origin_store_id,object_ulid,revision_id FROM object_heads
        WHERE origin_store_id=?1 AND object_ulid=?2 ORDER BY revision_id",
        params![origin, object],
        |r| Ok(json!(coordinate(r)?)),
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
                "source":coordinate(r)?, "verb":r.get::<_,String>(3)?, "to":to,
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
            let anchor = stored_value(r,3)?;
            Ok(json!({"evidence":coordinate(r)?,"anchor":anchor,"current":r.get::<_,bool>(4)?}))
        }).map(Value::Array)
}

fn reports(tx: Transaction<'_>, rows: Vec<Coordinate>) -> Result<BriefFacts, StoreError> {
    let mut heads = Vec::with_capacity(rows.len());
    let mut anchors = BTreeMap::new();
    for head in rows {
        let mut citations = Vec::new();
        let mut unresolved = Vec::new();
        let targets = select(&tx,
            "SELECT x.target_origin,x.target_object,x.target_revision,e.revision_id IS NOT NULL
             FROM event_edges x LEFT JOIN events e ON e.revision_id=x.target_revision
                AND e.origin_store_id=x.target_origin AND e.object_ulid=x.target_object
             WHERE x.source=?1 AND x.verb='cites' ORDER BY x.target_origin,x.target_object,x.target_revision",
            [&head.revision_id], |r| Ok((coordinate(r)?, r.get::<_,bool>(3)?)))?;
        for (target, present) in targets {
            if present {
                citations.push(target);
            } else {
                unresolved.push(target);
            }
        }
        for source in std::iter::once(&head).chain(&citations) {
            if let Entry::Vacant(entry) = anchors.entry(source.revision_id.clone()) {
                let pins = select(
                    &tx,
                    "SELECT anchor FROM event_anchors WHERE source=?1 ORDER BY ordinal",
                    [&source.revision_id],
                    |r| {
                        GitAnchor::try_from(&stored_value(r, 0)?).map_err(|e| {
                            rusqlite::Error::FromSqlConversionFailure(0, Type::Text, Box::new(e))
                        })
                    },
                )?;
                entry.insert(pins);
            }
        }
        let reviews = select(
            &tx,
            "SELECT h.origin_store_id,h.object_ulid,h.revision_id,h.canonical,x.verb
            FROM event_edges x JOIN object_heads h ON h.revision_id=x.source
            WHERE x.target_origin=?1 AND x.target_object=?2 AND x.target_revision=?3
                AND x.verb IN ('contradicts','verifies')
            ORDER BY h.origin_store_id,h.object_ulid,h.revision_id,x.verb",
            params![head.origin_store_id, head.object_ulid, head.revision_id],
            |r| {
                let mut body = stored_value(r, 3)?;
                let Value::String(text) = body["text"].take() else {
                    return Err(rusqlite::Error::FromSqlConversionFailure(
                        3,
                        Type::Blob,
                        Box::new(WireError::InvalidEvent),
                    ));
                };
                Ok(Review {
                    coordinate: coordinate(r)?,
                    verb: r.get(4)?,
                    author: body["origin"].take(),
                    text,
                })
            },
        )?;
        heads.push(HeadFacts {
            head,
            citations,
            unresolved,
            reviews,
        });
    }
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(BriefFacts { heads, anchors })
}

pub(crate) fn brief_for_object(
    db: &mut Connection,
    origin: &str,
    object: &str,
) -> Result<BriefFacts, StoreError> {
    let tx = db.transaction().map_err(StoreError::sqlite)?;
    let rows = select(
        &tx,
        "SELECT origin_store_id,object_ulid,revision_id FROM object_heads
        WHERE origin_store_id=?1 AND object_ulid=?2 ORDER BY revision_id",
        params![origin, object],
        coordinate,
    )?;
    reports(tx, rows)
}

pub(crate) fn brief_for_path(
    db: &mut Connection,
    repo: &str,
    path: &str,
) -> Result<BriefFacts, StoreError> {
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
        SELECT h.origin_store_id,h.object_ulid,h.revision_id FROM reporting r
        JOIN object_heads h ON h.revision_id=r.revision_id ORDER BY h.origin_store_id,h.object_ulid,h.revision_id",
        params![repo,path],coordinate)?;
    reports(tx, rows)
}
