-- Indexes supporting hourly cron pruning and per-channel envelope expiry purges.
CREATE INDEX IF NOT EXISTS idx_presence_last_seen ON presence (last_seen);
CREATE INDEX IF NOT EXISTS idx_push_devices_updated ON push_devices (updated);
CREATE INDEX IF NOT EXISTS idx_envelopes_channel_expiry ON envelopes (channel, expiry);
