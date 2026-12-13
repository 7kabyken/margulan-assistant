-- Margulan Assistant / SQLite schema v1
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
BEGIN;
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY NOT NULL,
  title TEXT NOT NULL CHECK(length(trim(title)) > 0),
  original_filename TEXT NOT NULL,
  storage_key TEXT NOT NULL UNIQUE,
  sha256 TEXT NOT NULL UNIQUE CHECK(length(sha256) = 64),
  format TEXT NOT NULL CHECK(format IN ('pdf','txt','md','html')),
  size_bytes INTEGER NOT NULL CHECK(size_bytes BETWEEN 1 AND 20971520),
  university_id TEXT NOT NULL DEFAULT 'margulan',
  category TEXT NOT NULL CHECK(category IN ('academic','procedures','financial','campus_life','mobility','contacts','other')),
  language TEXT NOT NULL DEFAULT 'unknown' CHECK(language IN ('ru','kk','en','mixed','unknown')),
  source_url TEXT,
  processing_authorized INTEGER NOT NULL CHECK(processing_authorized IN (0,1)),
  share_original INTEGER NOT NULL DEFAULT 0 CHECK(share_original IN (0,1)),
  version TEXT,
  approved_at TEXT,
  valid_from TEXT,
  valid_until TEXT,
  temporal_status TEXT NOT NULL DEFAULT 'unknown' CHECK(temporal_status IN ('unknown','verified_current','archived')),
  temporal_checked_at TEXT,
  page_count INTEGER CHECK(page_count IS NULL OR page_count > 0),
  summary TEXT,
  status TEXT NOT NULL DEFAULT 'uploaded' CHECK(status IN ('uploaded','processing','embedding','indexing','ready','failed','deleting')),
  chunk_count INTEGER NOT NULL DEFAULT 0 CHECK(chunk_count >= 0),
  index_revision TEXT,
  error_code TEXT,
  error_message TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK(source_url IS NOT NULL OR share_original = 1),
  CHECK(temporal_status <> 'verified_current' OR temporal_checked_at IS NOT NULL),
  CHECK(status <> 'ready' OR (processing_authorized = 1 AND chunk_count > 0 AND index_revision IS NOT NULL)),
  CHECK(status <> 'failed' OR error_code IS NOT NULL),
  CHECK(valid_from IS NULL OR valid_until IS NULL OR valid_from <= valid_until)
);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_category ON documents(category);
PRAGMA user_version = 1;
COMMIT;
