-- Multi-device APNs push registrations per channel.
-- Replaces the single-token channels.apns_token bottleneck so a user's
-- iPhone + iPad (or rotated device tokens) all receive doorbell pushes
-- and stale tokens can be pruned individually.

CREATE TABLE IF NOT EXISTS push_devices (
  channel TEXT NOT NULL,
  token   TEXT NOT NULL,
  sandbox INTEGER NOT NULL DEFAULT 0,
  updated INTEGER NOT NULL,
  PRIMARY KEY (channel, token)
);

CREATE INDEX IF NOT EXISTS idx_push_devices_channel ON push_devices (channel);

INSERT OR IGNORE INTO push_devices (channel, token, sandbox, updated)
SELECT channel, apns_token, apns_sandbox, created
FROM channels
WHERE apns_token IS NOT NULL AND apns_token != '';
