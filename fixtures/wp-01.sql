-- WP-01 SCHEMA from crates/trail-store/src/lib.rs at dd4ac82.
CREATE TABLE IF NOT EXISTS authority (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    store_id TEXT NOT NULL
);
INSERT INTO authority(singleton, store_id)
SELECT 1, lower(
    hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4' ||
    substr(hex(randomblob(2)), 2) || '-' || substr('89ab', 1 + (random() & 3), 1) ||
    substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))
) WHERE NOT EXISTS (SELECT 1 FROM authority);
CREATE TABLE IF NOT EXISTS events (
    revision_id TEXT PRIMARY KEY NOT NULL,
    origin_store_id TEXT NOT NULL,
    object_ulid TEXT NOT NULL,
    kind TEXT NOT NULL,
    is_creation INTEGER NOT NULL CHECK (is_creation IN (0, 1)),
    canonical BLOB NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_creation ON events(origin_store_id, object_ulid)
    WHERE is_creation = 1;
CREATE TABLE IF NOT EXISTS parents (
    child_id TEXT NOT NULL REFERENCES events(revision_id),
    parent_id TEXT NOT NULL REFERENCES events(revision_id),
    PRIMARY KEY (child_id, parent_id)
) WITHOUT ROWID;
