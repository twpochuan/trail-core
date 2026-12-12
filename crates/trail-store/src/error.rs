use rusqlite::ErrorCode;
use std::fmt;
use std::io;

/// A stable machine code and a human-readable diagnostic.
#[derive(Debug)]
pub struct StoreError {
    code: &'static str,
    detail: String,
}

impl StoreError {
    pub fn code(&self) -> &'static str {
        self.code
    }

    pub(crate) fn new(code: &'static str, detail: impl Into<String>) -> Self {
        Self {
            code,
            detail: detail.into(),
        }
    }

    pub(crate) fn context(self, scope: &str) -> Self {
        Self::new(self.code, format!("{scope} check failed. {}", self.detail))
    }

    pub(crate) fn io(error: io::Error) -> Self {
        let code = if error.kind() == io::ErrorKind::PermissionDenied {
            "store_permission_denied"
        } else {
            "store_io"
        };
        Self::new(code, error.to_string())
    }

    pub(crate) fn sqlite(error: rusqlite::Error) -> Self {
        let code = match error.sqlite_error_code() {
            Some(ErrorCode::DatabaseBusy | ErrorCode::DatabaseLocked) => "store_busy",
            Some(
                ErrorCode::PermissionDenied
                | ErrorCode::AuthorizationForStatementDenied
                | ErrorCode::ReadOnly,
            ) => "store_permission_denied",
            Some(ErrorCode::SystemIoFailure | ErrorCode::DiskFull | ErrorCode::CannotOpen) => {
                "store_io"
            }
            _ => "store_database",
        };
        Self::new(code, error.to_string())
    }
}

impl From<trail_model::WireError> for StoreError {
    fn from(error: trail_model::WireError) -> Self {
        Self::new(error.code(), error.to_string())
    }
}

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.detail)
    }
}

impl std::error::Error for StoreError {}
