use crate::error::StoreError;
use crate::events;
use crate::request::{invalid, nonempty, request};
use rusqlite::{params, Connection, OptionalExtension, Transaction, TransactionBehavior};
use serde_json::{json, Value};
use trail_model::valid_coordinate;

const MAX_GENERATION: i64 = 9_007_199_254_740_991;

pub(crate) const SCHEMA: &str = "
    CREATE TABLE refs (
        ref_key TEXT PRIMARY KEY NOT NULL,
        generation INTEGER NOT NULL CHECK(generation BETWEEN 0 AND 9007199254740991),
        target TEXT NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE ref_receipts (
        caller TEXT NOT NULL,
        request_id TEXT NOT NULL,
        intent TEXT NOT NULL,
        reply TEXT NOT NULL,
        PRIMARY KEY(caller, request_id)
    ) WITHOUT ROWID;
";

pub(crate) fn alias_request(input: &[u8]) -> Result<(String, String), StoreError> {
    let body = request(input, "lookup_alias", &["op", "key", "value"])?;
    let key = body["key"].as_str().ok_or_else(invalid)?;
    let value = body["value"].as_str().ok_or_else(invalid)?;
    Ok((key.to_owned(), value.to_owned()))
}

pub(crate) fn resolve_target(
    connection: &Connection,
    origin: &str,
    object: &str,
    revision: &str,
) -> Result<(), StoreError> {
    if events::has_coordinate(connection, origin, object, revision)? {
        Ok(())
    } else {
        Err(StoreError::new(
            "target_not_found",
            "Local ref target does not exist at this coordinate",
        ))
    }
}

fn decode_stored(text: &str) -> Result<Value, StoreError> {
    serde_json::from_str(text).map_err(|e| StoreError::new("store_database", e.to_string()))
}

pub(crate) fn get(connection: &Connection, key: &str) -> Result<Value, StoreError> {
    if key.is_empty() {
        return Err(invalid());
    }
    let current: Option<(i64, String)> = connection
        .query_row(
            "SELECT generation, target FROM refs WHERE ref_key = ?1",
            [key],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()
        .map_err(StoreError::sqlite)?;
    let (generation, target) = match current {
        Some((generation, target)) => (generation, decode_stored(&target)?),
        None => (0, Value::Null),
    };
    Ok(json!({"code":"ok","generation":generation,"target":target}))
}

fn recorded(
    db: &Connection,
    caller: &str,
    id: &str,
) -> Result<Option<(String, String)>, StoreError> {
    db.query_row(
        "SELECT intent, reply FROM ref_receipts WHERE caller = ?1 AND request_id = ?2",
        params![caller, id],
        |row| Ok((row.get(0)?, row.get(1)?)),
    )
    .optional()
    .map_err(StoreError::sqlite)
}

pub(crate) fn receipt(
    db: &Transaction<'_>,
    authority: &str,
    raw: &[u8],
) -> Result<Value, StoreError> {
    let value = request(raw, "receipt", &["op", "store_id", "caller", "request_id"])?;
    let body = value.as_object().ok_or_else(invalid)?;
    let store = nonempty(body, "store_id")?;
    let caller = nonempty(body, "caller")?;
    let id = nonempty(body, "request_id")?;
    if !trail_model::is_uuid(store) {
        return Err(invalid());
    }
    if store != authority {
        return Err(StoreError::new(
            "authority_mismatch",
            "The selected authority differs from the request",
        ));
    }
    let receipt = match recorded(db, caller, id)? {
        Some((intent, reply)) => {
            json!({"intent":decode_stored(&intent)?,"reply":decode_stored(&reply)?})
        }
        None => Value::Null,
    };
    Ok(json!({"code":"ok","store_id":authority,"caller":caller,"request_id":id,"receipt":receipt}))
}

pub(crate) fn cas(connection: &mut Connection, raw: &[u8]) -> Result<Value, StoreError> {
    let value = request(
        raw,
        "cas",
        &[
            "op",
            "ref_key",
            "caller",
            "request_id",
            "expected_generation",
            "target",
        ],
    )?;
    let body = value.as_object().ok_or_else(invalid)?;
    let key = nonempty(body, "ref_key")?;
    let caller = nonempty(body, "caller")?;
    let id = nonempty(body, "request_id")?;
    let expected = body["expected_generation"]
        .as_i64()
        .filter(|n| (0..=MAX_GENERATION).contains(n))
        .ok_or_else(invalid)?;
    let target = &body["target"];
    if !target.is_null() && !valid_coordinate(target) {
        return Err(invalid());
    }
    // The strict wire reader canonicalizes object order and preserves string values.
    let intent = value.to_string();
    let tx = connection
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(StoreError::sqlite)?;
    if let Some((stored_intent, reply)) = recorded(&tx, caller, id)? {
        if intent != stored_intent {
            return Err(StoreError::new(
                "request_id_conflict",
                "Request ID already identifies a different intent",
            ));
        }
        return decode_stored(&reply);
    }

    let generation: i64 = tx
        .query_row(
            "SELECT generation FROM refs WHERE ref_key = ?1",
            [key],
            |row| row.get(0),
        )
        .optional()
        .map_err(StoreError::sqlite)?
        .unwrap_or(0);
    if expected != generation {
        return Err(StoreError::new(
            "generation_conflict",
            "Ref generation changed",
        ));
    }
    if !target.is_null() {
        resolve_target(
            &tx,
            target["origin_store_id"].as_str().ok_or_else(invalid)?,
            target["object_ulid"].as_str().ok_or_else(invalid)?,
            target["revision_id"].as_str().ok_or_else(invalid)?,
        )?;
    }
    if generation == MAX_GENERATION {
        return Err(StoreError::new(
            "generation_exhausted",
            "Ref reached the largest safe generation",
        ));
    }
    let next = generation + 1;
    let reply = json!({"code":"ok","generation":next,"target":target});
    tx.execute(
        "INSERT INTO refs(ref_key, generation, target) VALUES (?1, ?2, ?3)
         ON CONFLICT(ref_key) DO UPDATE SET generation=excluded.generation, target=excluded.target",
        params![key, next, target.to_string()],
    )
    .map_err(StoreError::sqlite)?;
    tx.execute(
        "INSERT INTO ref_receipts(caller, request_id, intent, reply) VALUES (?1, ?2, ?3, ?4)",
        params![caller, id, intent, reply.to_string()],
    )
    .map_err(StoreError::sqlite)?;
    tx.commit().map_err(StoreError::sqlite)?;
    Ok(reply)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generation_limit_preserves_receipt_and_refusal_precedence() {
        let mut db = Connection::open_in_memory().unwrap();
        crate::schema::create_current(&db).unwrap();
        let make = |key, id, generation, target: Value| {
            json!({"op":"cas","ref_key":key,
            "caller":"alex","request_id":id,"expected_generation":generation,"target":target})
            .to_string()
        };
        let key = "maximum";
        db.execute(
            "INSERT INTO refs VALUES(?1,?2,'null')",
            params![key, MAX_GENERATION - 1],
        )
        .unwrap();
        let accepted = make(key, "final", MAX_GENERATION - 1, Value::Null);
        let original = cas(&mut db, accepted.as_bytes()).unwrap();
        assert_eq!(original["generation"], MAX_GENERATION);
        assert_eq!(cas(&mut db, accepted.as_bytes()).unwrap(), original);
        let absent = json!({"origin_store_id":"11111111-1111-4111-8111-111111111111",
            "object_ulid":"01ARZ3NDEKTSV4RRFFQ69G5FAV","revision_id":format!("sha256:{}","0".repeat(64))});
        for (raw, code) in [
            (
                make(key, "final", MAX_GENERATION, Value::Null),
                "request_id_conflict",
            ),
            (make(key, "fresh", 0, absent.clone()), "generation_conflict"),
            (
                make(key, "fresh", MAX_GENERATION, absent),
                "target_not_found",
            ),
            (
                make(key, "fresh", MAX_GENERATION, Value::Null),
                "generation_exhausted",
            ),
        ] {
            assert_eq!(cas(&mut db, raw.as_bytes()).unwrap_err().code(), code);
        }
        assert_eq!(get(&db, key).unwrap(), original);
        assert_eq!(
            cas(
                &mut db,
                make("different", "fresh", 0, Value::Null).as_bytes()
            )
            .unwrap()["generation"],
            1
        );
    }
}
