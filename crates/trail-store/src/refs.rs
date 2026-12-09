use crate::error::StoreError;
use crate::events;
use rusqlite::Connection;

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
