-- Gavel owner decision 2026-12-01: new sessions default to frozen claims2car-12-v1.
-- Existing session protocol values and immutable manifests are intentionally unchanged.
ALTER TABLE faos.sessions
    ALTER COLUMN capture_protocol_version SET DEFAULT 'claims2car-12-v1';
