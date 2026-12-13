-- Internal corpus provenance and publication state. Public schema v1 is applied first.
BEGIN;
CREATE TABLE IF NOT EXISTS ingestion (
    document_id TEXT PRIMARY KEY NOT NULL REFERENCES documents(id),
    source_id TEXT NOT NULL,
    source_scope TEXT NOT NULL CHECK(source_scope IN ('national','university')),
    provenance TEXT NOT NULL,
    pending_revision TEXT,
    statistics TEXT
);
CREATE INDEX IF NOT EXISTS idx_ingestion_source ON ingestion(source_id);
PRAGMA user_version = 2;
COMMIT;
