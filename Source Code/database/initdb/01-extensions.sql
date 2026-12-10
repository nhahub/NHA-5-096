-- Runs only when the data directory is empty (first start). Migration 0001 also enables this extension.
CREATE EXTENSION IF NOT EXISTS pgcrypto;
