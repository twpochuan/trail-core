//! One short transaction per page. A continuation identifies a position
//! within this query, not a read transaction or a grant of access.
use crate::{
    cuts,
    error::StoreError,
    request::{invalid, request},
};
use rusqlite::{params, params_from_iter, Connection, ToSql};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use trail_model::{namespaced, parse_json, valid_coordinate, valid_object_key};

fn too_small() -> StoreError {
    StoreError::new(
        "page_too_small",
        "Increase max_bytes and retry the same position",
    )
}

fn positive(value: &Value) -> Result<usize, StoreError> {
    value
        .as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .filter(|n| *n > 0)
        .ok_or_else(invalid)
}

// Limits may change on a retry. The cut, query and ordering cannot.
fn cursor(scope: &Sha256, position: i64) -> String {
    let hash = scope
        .clone()
        .chain_update(position.to_be_bytes())
        .finalize();
    format!("{position}.{hash:x}")
}

fn resume(scope: &Sha256, after: &Value, (start, end): (i64, i64)) -> Result<i64, StoreError> {
    if after.is_null() {
        return Ok(start);
    }
    let text = after.as_str().ok_or_else(invalid)?;
    text.split_once('.')
        .and_then(|(s, _)| s.parse::<i64>().ok())
        .filter(|p| *p > start && *p <= end && cursor(scope, *p) == text)
        .ok_or_else(|| {
            StoreError::new(
                "invalid_cursor",
                "Restart the original query at a retained cut",
            )
        })
}

// A full traversal follows first capture and digest order. The two indexed
// selections use digest order to seek in by_object and edges_to directly.
fn selection(query: &Value) -> Result<(&'static str, Vec<&str>), StoreError> {
    if query == "all"
        || query
            .as_object()
            .is_some_and(|q| q.len() == 1 && q.contains_key("since"))
    {
        return Ok((
            "SELECT position, revision_id FROM read_members
                WHERE position>?1 AND position<=?2 ORDER BY position",
            vec![],
        ));
    }
    let fields = query
        .as_object()
        .filter(|m| m.len() == 1)
        .ok_or_else(invalid)?;
    let (name, value) = fields.iter().next().ok_or_else(invalid)?;
    let field = |key: &str| value[key].as_str().ok_or_else(invalid);
    match name.as_str() {
        "kind" => Ok((
            "SELECT position, revision_id FROM read_members JOIN events USING(revision_id)
             WHERE position>?1 AND position<=?2 AND kind=?3 ORDER BY position",
            vec![value.as_str().filter(|s| namespaced(s)).ok_or_else(invalid)?],
        )),
        "object" if valid_object_key(value) => Ok((
            "SELECT m.position, e.revision_id FROM events e JOIN read_members m USING(revision_id)
             WHERE e.revision_id>coalesce((SELECT revision_id FROM read_members WHERE position=?1),'')
               AND m.position<=?2 AND e.origin_store_id=?3 AND e.object_ulid=?4 ORDER BY e.revision_id",
            vec![field("origin_store_id")?, field("object_ulid")?],
        )),
        "exact" | "incoming" if valid_coordinate(value) => {
            let sql = if name == "exact" {
                "SELECT position, revision_id FROM events JOIN read_members USING(revision_id)
                 WHERE position>?1 AND position<=?2 AND origin_store_id=?3 AND object_ulid=?4 AND revision_id=?5"
            } else {
                "SELECT m.position, x.source FROM event_edges x JOIN read_members m ON m.revision_id=x.source
                 WHERE x.source>coalesce((SELECT revision_id FROM read_members WHERE position=?1),'')
                   AND m.position<=?2 AND x.target_origin=?3 AND x.target_object=?4 AND x.target_revision=?5
                 GROUP BY x.source ORDER BY x.source"
            };
            Ok((sql, vec![field("origin_store_id")?, field("object_ulid")?, field("revision_id")?]))
        }
        _ => Err(invalid()),
    }
}

pub(crate) fn read(db: &mut Connection, raw: &[u8]) -> Result<Value, StoreError> {
    let request = request(
        raw,
        "page",
        &["op", "cut", "query", "after", "limit", "max_bytes"],
    )?;
    let cut = request["cut"]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(invalid)?;
    let limit = positive(&request["limit"])?;
    let budget = positive(&request["max_bytes"])?;
    let query = &request["query"];
    let (sql, values) = selection(query)?;
    let since = query
        .get("since")
        .map(|v| v.as_str().filter(|s| !s.is_empty()).ok_or_else(invalid))
        .transpose()?;
    let tx = db.transaction().map_err(StoreError::sqlite)?;
    let (lower, end) = cuts::interval(&tx, since, cut)?;
    let scope = Sha256::new()
        .chain_update(b"trail-core/page/1\0")
        .chain_update(cut)
        .chain_update(query.to_string());
    let start = resume(&scope, &request["after"], (lower, end))?;
    if start != lower {
        cuts::check_position(&tx, start)?;
    }
    let mut scan = tx.prepare_cached(sql).map_err(StoreError::sqlite)?;
    let mut args: Vec<&dyn ToSql> = vec![&start, &end];
    args.extend(values.iter().map(|s| s as &dyn ToSql));
    let mut matches = scan
        .query_map(params_from_iter(args), |r| {
            Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?))
        })
        .map_err(StoreError::sqlite)?;
    let mut detail = tx.prepare_cached(
        "SELECT CASE WHEN length(e.canonical)<=?3 THEN e.canonical END,
             NOT EXISTS (SELECT 1 FROM parents p JOIN read_members child ON child.revision_id=p.child_id
                         WHERE p.parent_id=e.revision_id AND child.position<=?2)
         FROM events e WHERE e.revision_id=?1"
    ).map_err(StoreError::sqlite)?;

    let mut page = json!({"cut":cut,"items":[],"next":null});
    let mut items = Vec::new();
    let mut bytes = page.to_string().len() + 1;
    if bytes > budget {
        return Err(too_small());
    }
    // Only an unfiltered range promises every position in sequence.
    let mut previous = start;
    let mut advance = || {
        let row = matches.next().transpose().map_err(StoreError::sqlite)?;
        if query == "all" || since.is_some() {
            match &row {
                Some((pos, _)) if *pos == previous + 1 => previous = *pos,
                None if previous == end => {}
                _ => return Err(cuts::damaged()),
            }
        }
        Ok(row)
    };
    let mut row = advance()?;
    let matched = row.is_some();
    while let Some((position, id)) = row {
        // Look ahead by one key. Never read a second body just to decide
        // whether this response needs a continuation.
        row = advance()?;
        let next = row.as_ref().map(|_| cursor(&scope, position));
        // Replace the four bytes of JSON null with the quoted cursor.
        let metadata = next.as_ref().map_or(0, |s| s.len() - 2);
        let remaining = budget.saturating_sub(bytes + metadata + usize::from(!items.is_empty()));
        let (raw, current): (Option<Vec<u8>>, bool) = detail
            .query_row(params![id, end, remaining as i64], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })
            .map_err(StoreError::sqlite)?;
        let Some(body) = raw else { break };
        let body = parse_json(&body)
            .map_err(|_| StoreError::new("damaged_history", "Invalid event body"))?;
        let item = json!({"revision_id":id,"body":body,"current":current});
        let len = item.to_string().len();
        if len > remaining {
            break;
        }
        bytes += len + usize::from(!items.is_empty());
        items.push(item);
        page["next"] = json!(next);
        if items.len() == limit {
            break;
        }
    }
    if matched && items.is_empty() {
        return Err(too_small());
    }
    page["items"] = Value::Array(items);
    Ok(page)
}
