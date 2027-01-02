-- Per-device zero-PII APNs delivery preferences and non-critical rate-limiting.
-- Allows a paired phone to pause, quiet-hour-gate, cooldown, or restrict coarse
-- push categories immediately at the blind relay edge even when a Mac is offline.

ALTER TABLE push_devices ADD COLUMN prefs_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE push_devices ADD COLUMN last_push_at INTEGER NOT NULL DEFAULT 0;
