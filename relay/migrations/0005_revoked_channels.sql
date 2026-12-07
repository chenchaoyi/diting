-- Tombstone unpaired channels so stale clients holding revoked bearer tokens
-- cannot resurrect a deleted channel via TOFU authorizeOrBind().
CREATE TABLE IF NOT EXISTS revoked_channels (
  channel    TEXT PRIMARY KEY,
  revoked_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revoked_channels_at ON revoked_channels (revoked_at);
